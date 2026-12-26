"""Stop the demo service, wait for an incident, start it again, wait for the recovery.

Run `docker compose up -d --build --wait` first. GitHub Actions runs this on every push.
"""

import json
import subprocess
import time
import urllib.request

SHOP = "Demo shop"
started = time.monotonic()


def say(text):
    print(f"{time.monotonic() - started:6.1f}s  {text}", flush=True)


def shop_incidents():
    with urllib.request.urlopen("http://127.0.0.1:8000/api/incidents", timeout=5) as reply:
        return [i for i in json.load(reply) if i["monitor"] == SHOP]


def compose(*command):
    say("docker compose " + " ".join(command))
    subprocess.run(["docker", "compose", *command], check=True, capture_output=True)


def wait_for(what, condition, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := condition():
            return found
        time.sleep(0.5)
    raise SystemExit(f"Gave up after {seconds}s waiting for: {what}")


before = {i["id"] for i in shop_incidents()}


def new_incident(resolved):
    for incident in shop_incidents():
        # Wait for the alert too: it is sent in the background, just after the incident changes.
        kinds = [a["kind"] for a in incident["alerts"] if a["delivered"]]
        wanted = "close" if resolved else "open"
        if incident["id"] not in before and wanted in kinds:
            return incident


say("Checking that the shop is healthy")
assert all(i["resolved_at"] for i in shop_incidents()), "the shop already has an open incident"

compose("stop", "demo")
incident = wait_for("an open incident", lambda: new_incident(resolved=False))
say(f"Incident {incident['id']} opened: {incident['cause']}")

compose("start", "demo")
incident = wait_for("the recovery", lambda: new_incident(resolved=True))
say(f"Incident {incident['id']} closed by itself after {incident['duration']}")
