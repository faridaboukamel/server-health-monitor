"""A pretend shop that can be broken on purpose. Standard library only.

Port 8080: control page at / and the monitored endpoint at /health
Port 8443: the same over HTTPS, with a certificate created at start-up
"""

import os
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

MODES = {
    "ok": "Healthy: answers 200 straight away",
    "error": "Broken: answers 503",
    "slow": "Slow: answers 200 after 3 seconds",
}
mode = "ok"

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>Demo shop controls</title>
<style>body{{font:18px/1.5 system-ui;max-width:32rem;margin:3rem auto;padding:0 1rem}}
button{{font:inherit;display:block;width:100%;padding:.7rem;margin:.6rem 0;text-align:left}}</style>
<h1>Demo shop controls</h1><p>Now: <strong>{current}</strong></p>
<form method="post" action="/mode">{buttons}</form>
<p>For a full outage, run <code>docker compose stop demo</code>.</p></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            if mode == "slow":
                time.sleep(3)
            self.reply(503 if mode == "error" else 200, mode, "text/plain")
        elif self.path == "/":
            buttons = "".join(
                f'<button name="mode" value="{key}">{text}</button>' for key, text in MODES.items()
            )
            self.reply(200, PAGE.format(current=MODES[mode], buttons=buttons), "text/html")
        else:
            self.reply(404, "not found", "text/plain")

    def do_POST(self):
        global mode
        body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000)).decode()
        wanted = parse_qs(body).get("mode", [""])[0]
        if self.path != "/mode" or wanted not in MODES:
            return self.reply(400, "unknown mode", "text/plain")
        mode = wanted
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def reply(self, status, text, content_type):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def make_certificate(folder: Path, days: str) -> tuple[Path, Path]:
    certificate, key = folder / "demo.crt", Path("/tmp/demo.key")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", days]
        + ["-subj", "/CN=demo", "-addext", "subjectAltName=DNS:demo,DNS:localhost"]
        + ["-addext", "keyUsage=critical,digitalSignature,keyCertSign"]
        + ["-out", str(certificate), "-keyout", str(key)],
        check=True,
        capture_output=True,
    )
    return certificate, key


if __name__ == "__main__":
    folder = Path(os.environ.get("CERT_DIR", "/certs"))
    certificate, key = make_certificate(folder, os.environ.get("CERT_DAYS", "90"))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    secure = ThreadingHTTPServer(("", 8443), Handler)
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    threading.Thread(target=secure.serve_forever, daemon=True).start()
    print("Demo shop ready on 8080 (HTTP) and 8443 (HTTPS)", flush=True)
    ThreadingHTTPServer(("", 8080), Handler).serve_forever()
