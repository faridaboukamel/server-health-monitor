"""The checks themselves. Each one returns a Result and never raises."""

import asyncio
import socket
import ssl
import time
from dataclasses import dataclass

import httpx
import psutil

from .config import HttpMonitor, Monitor, TlsMonitor


@dataclass
class Result:
    ok: bool
    message: str
    value: float | None = None  # ms, days or percent, depending on the check type


async def run_check(monitor: Monitor) -> Result:
    """Run one check. Any error, expected or not, counts as a failed check."""
    try:
        if monitor.type == "http":
            return await check_http(monitor)
        if monitor.type == "tls":
            return await asyncio.to_thread(check_tls, monitor)
        return await asyncio.to_thread(check_resource, monitor)
    except Exception as error:
        return Result(False, f"Check could not run: {type(error).__name__}: {error}"[:300])


async def check_http(monitor: HttpMonitor) -> Result:
    # Redirects are not followed, so a site cannot send us to a host that is not in the config.
    # trust_env=False ignores proxy settings, so we time the direct connection.
    headers = {"User-Agent": "server-health-monitor/1.0"}
    async with httpx.AsyncClient(
        follow_redirects=False, trust_env=False, timeout=None, headers=headers
    ) as client:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(monitor.timeout_seconds):
                # stream() returns once the headers arrive; the body is never downloaded.
                async with client.stream("GET", monitor.url) as response:
                    elapsed = (time.perf_counter() - started) * 1000
        except TimeoutError:
            return Result(False, f"No response within {monitor.timeout_seconds:g} s")
        except httpx.HTTPError as error:
            return Result(False, f"Could not connect: {error or type(error).__name__}"[:300])

    if response.status_code != monitor.expected_status:
        message = f"HTTP {response.status_code}, expected {monitor.expected_status}"
        return Result(False, message, elapsed)
    if elapsed > monitor.max_response_ms:
        message = f"Slow: {elapsed:.0f} ms, limit {monitor.max_response_ms:g} ms"
        return Result(False, message, elapsed)
    return Result(True, f"HTTP {response.status_code} in {elapsed:.0f} ms", elapsed)


def check_tls(monitor: TlsMonitor) -> Result:
    # The default context also verifies the chain and the host name, so an expired,
    # untrusted or mismatched certificate fails during the handshake.
    context = ssl.create_default_context(cafile=monitor.ca_file)
    address = (monitor.host, monitor.port)
    try:
        with socket.create_connection(address, timeout=monitor.timeout_seconds) as raw:
            with context.wrap_socket(raw, server_hostname=monitor.host) as connection:
                expires = ssl.cert_time_to_seconds(connection.getpeercert()["notAfter"])
    except ssl.SSLCertVerificationError as error:
        return Result(False, f"Certificate rejected: {error.verify_message}")
    except OSError as error:
        return Result(False, f"Could not connect: {error}"[:300])

    days = (expires - time.time()) / 86400
    message = f"Certificate expires in {days:.1f} days"
    if days < monitor.min_days:
        return Result(False, f"{message}, limit {monitor.min_days:g}", days)
    return Result(True, message, days)


def check_resource(monitor: Monitor) -> Result:
    if monitor.type == "disk":
        percent = psutil.disk_usage(monitor.path).percent
    elif monitor.type == "memory":
        percent = psutil.virtual_memory().percent
    else:
        percent = psutil.cpu_percent(interval=1)  # average over one second

    message = f"{percent:.1f}% used"
    if percent > monitor.max_percent:
        return Result(False, f"{message}, limit {monitor.max_percent:g}%", percent)
    return Result(True, message, percent)
