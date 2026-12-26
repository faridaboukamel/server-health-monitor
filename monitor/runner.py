"""Runs every monitor on its own timer."""

import asyncio
import logging
import time

from .alerts import active_channels, alert_text, deliver
from .checks import run_check
from .config import Config, Monitor
from .store import Store

log = logging.getLogger("monitor")


class Runner:
    def __init__(self, config: Config, store: Store):
        self.config = config
        self.store = store
        self.last_run: dict[str, float] = {}
        self.sending: set[asyncio.Task] = set()

    async def run(self) -> None:
        now = time.time()
        self.store.forget_removed_monitors([m.name for m in self.config.monitors], now)
        for monitor in self.config.monitors:
            self.last_run[monitor.name] = now
        channels = ", ".join(active_channels())
        log.info("Watching %d targets. Alerts: %s", len(self.config.monitors), channels)
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.prune_loop())
            for monitor in self.config.monitors:
                tasks.create_task(self.monitor_loop(monitor))

    async def monitor_loop(self, monitor: Monitor) -> None:
        while True:
            started = time.monotonic()
            try:
                await self.check_once(monitor)
            except Exception:  # a full disk, for example: log it and keep trying
                log.exception("Could not process the check for %s", monitor.name)
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(0, monitor.interval_seconds - elapsed))

    async def check_once(self, monitor: Monitor) -> None:
        result = await run_check(monitor)
        now = time.time()
        incident = self.store.record(monitor, result, now)
        self.last_run[monitor.name] = now
        if incident:
            # Sent in the background, so a slow Slack or mail server never delays the checks.
            task = asyncio.create_task(self.send_alerts(incident))
            self.sending.add(task)
            task.add_done_callback(self.sending.discard)

    async def send_alerts(self, incident: dict) -> None:
        async def send_one(channel, send):
            delivered, detail = await asyncio.to_thread(deliver, send, alert_text(incident))
            self.store.add_alert(
                incident["id"], time.time(), incident["event"], channel, delivered, detail
            )

        await asyncio.gather(*(send_one(*item) for item in active_channels().items()))

    async def prune_loop(self) -> None:
        while True:
            self.store.prune(time.time() - self.config.settings.retention_days * 86400)
            await asyncio.sleep(3600)

    def is_stale(self, monitor: Monitor) -> bool:
        """True when a monitor has stopped producing results, whatever the reason."""
        allowed = 3 * monitor.interval_seconds + monitor.timeout_seconds
        return time.time() - self.last_run.get(monitor.name, 0) > allowed
