import json
import smtplib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from monitor import alerts

OPEN = {"event": "open", "monitor": "Shop", "cause": "HTTP 503", "started_at": 0}
CLOSED = OPEN | {"event": "close", "resolved_at": 130}


def test_alert_wording():
    assert alerts.alert_text(OPEN) == (
        "[DOWN] Shop: HTTP 503 (failing since 1970-01-01 00:00:00 UTC)"
    )
    assert alerts.alert_text(CLOSED) == "[RECOVERED] Shop: back to normal after 2m 10s"


def test_only_the_console_is_on_by_default():
    assert list(alerts.active_channels()) == ["console"]


def test_slack_posts_escaped_json(monkeypatch):
    received = []

    class FakeSlack(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), FakeSlack)
    threading.Thread(target=server.handle_request, daemon=True).start()
    monkeypatch.setenv("SLACK_WEBHOOK_URL", f"http://127.0.0.1:{server.server_port}/hook")
    alerts.active_channels()["slack"]("down <!channel> & out")
    server.server_close()
    assert received == [{"text": "down &lt;!channel&gt; &amp; out"}]


def test_email_uses_starttls_and_logs_in(monkeypatch):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, context):
            calls.append("starttls")

        def login(self, user, password):
            calls.append("login")

        def send_message(self, message):
            calls.append(message["Subject"])

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("SMTP_HOST", "mail.example.com")
    monkeypatch.setenv("SMTP_USER", "me")
    monkeypatch.setenv("ALERT_EMAIL_FROM", "monitor@example.com")
    monkeypatch.setenv("ALERT_EMAIL_TO", "me@example.com")
    alerts.active_channels()["email"]("[DOWN] Shop")
    assert calls == [("mail.example.com", 587), "starttls", "login", "[DOWN] Shop"]


def test_delivery_retries_then_gives_up_without_leaking_the_url(caplog):
    attempts = []

    def flaky(text):
        attempts.append(text)
        if len(attempts) < 3:
            raise OSError("https://hooks.example.com/secret")

    assert alerts.deliver(flaky, "hi", wait_seconds=0) == (True, "sent on attempt 3")

    def broken(text):
        raise OSError("https://hooks.example.com/secret")

    delivered, detail = alerts.deliver(broken, "hi", wait_seconds=0)
    assert not delivered and "OSError" in detail
    assert "secret" not in caplog.text + detail
