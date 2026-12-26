"""These run the real checks against real local servers, not mocks."""

import asyncio
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import psutil
import pytest

from demo.service import make_certificate
from monitor.checks import run_check
from monitor.config import Config


class Handler(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        Handler.hits.append(self.path)
        if self.path == "/slow":
            time.sleep(0.4)
        self.send_response({"/broken": 503, "/redirect": 302}.get(self.path, 200))
        self.send_header("Location", "/elsewhere")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    Handler.hits = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def check(**monitor):
    config = Config.model_validate({"monitors": [{"name": "Test", **monitor}]})
    return asyncio.run(run_check(config.monitors[0]))


def check_url(server, path, **extra):
    return check(type="http", url=f"http://127.0.0.1:{server.server_port}{path}", **extra)


def test_http_good(server):
    result = check_url(server, "/")
    assert result.ok and result.value > 0


def test_http_wrong_status(server):
    result = check_url(server, "/broken")
    assert not result.ok and "503, expected 200" in result.message


def test_http_too_slow(server):
    result = check_url(server, "/slow", max_response_ms=100)
    assert not result.ok and result.value >= 400 and "Slow" in result.message


def test_http_timeout(server):
    result = check_url(server, "/slow", timeout_seconds=0.1)
    assert not result.ok and "No response within 0.1 s" in result.message


def test_redirects_are_not_followed(server):
    assert not check_url(server, "/redirect").ok
    assert Handler.hits == ["/redirect"]


def test_http_nothing_listening():
    result = check(type="http", url="http://127.0.0.1:1/")
    assert not result.ok and result.value is None and "Could not connect" in result.message


@pytest.fixture
def tls_server(server, tmp_path):
    certificate, key = make_certificate(tmp_path, days="10")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    return {"type": "tls", "host": "localhost", "port": server.server_port}, str(certificate)


def test_tls_days_left(tls_server):
    target, ca = tls_server
    good = check(**target, ca_file=ca, min_days=5)
    assert good.ok and 9.9 < good.value <= 10
    expiring = check(**target, ca_file=ca, min_days=14)
    assert not expiring.ok and "limit 14" in expiring.message


def test_tls_untrusted(tls_server):
    target, _ = tls_server
    untrusted = check(**target)
    assert not untrusted.ok and "self-signed" in untrusted.message


def test_tls_wrong_host_name(tls_server):
    target, ca = tls_server
    result = check(**(target | {"host": "127.0.0.1"}), ca_file=ca)
    assert not result.ok and "Certificate rejected" in result.message


@pytest.mark.parametrize("kind", ["disk", "memory", "cpu"])
@pytest.mark.parametrize("percent, ok", [(89.9, True), (90.1, False)])
def test_server_limits(monkeypatch, kind, percent, ok):
    usage = SimpleNamespace(percent=percent)
    monkeypatch.setattr(psutil, "disk_usage", lambda path: usage)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: usage)
    monkeypatch.setattr(psutil, "cpu_percent", lambda interval: percent)
    result = check(type=kind, max_percent=90)
    assert result.ok is ok and result.value == percent


def test_a_check_that_cannot_run_counts_as_failed():
    result = check(type="disk", path="/no/such/folder")
    assert not result.ok and "FileNotFoundError" in result.message
