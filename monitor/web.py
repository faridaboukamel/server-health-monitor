"""The dashboard and its JSON API."""

import asyncio
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import UNITS, Config
from .incidents import status_label
from .runner import Runner
from .store import Store

HISTORY_POINTS = 240


class NewNote(BaseModel):
    text: str = Field(min_length=1, max_length=1000, pattern=r"\S")


def create_app(config: Config, store: Store, start_runner: bool = True) -> FastAPI:
    runner = Runner(config, store)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(runner.run()) if start_runner else None
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Server health monitor", lifespan=lifespan)
    app.state.runner = runner
    # Refusing unknown Host headers stops a hostile web page from reaching a dashboard on
    # localhost by pointing its own domain name at 127.0.0.1 (DNS rebinding).
    hosts = os.environ.get("ALLOWED_HOSTS") or "localhost,127.0.0.1"
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.strip() for h in hosts.split(",")])

    # The handlers are async so that all database work happens on one thread.

    @app.get("/healthz")
    async def healthz(response: Response):
        """Is the monitor itself still doing its job? Docker uses this."""
        stale = [m.name for m in config.monitors if runner.is_stale(m)]
        if stale:
            response.status_code = 503
        return {"ok": not stale, "stale": stale}

    @app.get("/api/status")
    async def status():
        now = time.time()
        monitors = []
        for m in config.monitors:
            recent = store.recent_checks(m.name)
            monitors.append(
                {
                    "name": m.name,
                    "type": m.type,
                    "target": m.target,
                    "unit": UNITS[m.type],
                    "limit": m.limit,
                    "status": status_label(store.state(m.name)),
                    "stale": runner.is_stale(m),
                    "latest": recent[-1] if recent else None,
                    "recent": [bool(check["ok"]) for check in recent],
                    "pass_rate_24h": store.pass_rate(m.name, now - 86400),
                }
            )
        return {
            "now": now,
            "sample_data": store.get_meta("sample_data") is not None,
            "monitors": monitors,
        }

    @app.get("/api/history")
    async def history(monitor: str, minutes: int = Query(60, ge=1, le=43200)):
        found = next((m for m in config.monitors if m.name == monitor), None)
        if found is None:
            raise HTTPException(404, "No such monitor")
        now = time.time()
        bucket = max(found.interval_seconds, minutes * 60 / HISTORY_POINTS)
        since = now - minutes * 60
        return {
            "since": since,
            "until": now,
            "bucket_seconds": bucket,
            "points": store.history(monitor, since, bucket),
        }

    @app.get("/api/incidents")
    async def incidents():
        return store.incidents(time.time())

    @app.post("/api/incidents/{incident_id}/notes", status_code=201)
    async def add_note(incident_id: int, note: NewNote):
        if store.incident(incident_id) is None:
            raise HTTPException(404, "No such incident")
        store.add_note(incident_id, time.time(), note.text.strip())
        return {"ok": True}

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
    return app
