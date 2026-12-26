import asyncio

import pytest
from fastapi.testclient import TestClient

from monitor import runner as runner_module
from monitor.checks import Result
from monitor.runner import Runner
from monitor.web import create_app

SHOP = {"name": "Shop", "type": "http", "url": "http://shop.example/"}


@pytest.fixture
def config(make_config):
    return make_config(SHOP, failure_threshold=2, recovery_threshold=1)


@pytest.fixture
def client(config, store):
    app = create_app(config, store, start_runner=False)
    with TestClient(app, base_url="http://localhost") as client:
        yield client


def fail_twice(config, store):
    for at in (1, 2):
        store.record(config.monitors[0], Result(False, "HTTP 503"), at)


def test_outage_alerts_once_and_recovery_alerts_once(config, store, monkeypatch):
    results = iter([False, False, False, True, True])

    async def fake_check(monitor):
        ok = next(results)
        return Result(ok, "good" if ok else "bad")

    monkeypatch.setattr(runner_module, "run_check", fake_check)

    async def scenario():
        runner = Runner(config, store)
        for _ in range(5):
            await runner.check_once(config.monitors[0])
            await asyncio.gather(*runner.sending)

    asyncio.run(scenario())
    [incident] = store.incidents(now=0)
    assert [(a["kind"], a["channel"], a["delivered"]) for a in incident["alerts"]] == [
        ("open", "console", 1),
        ("close", "console", 1),
    ]


def test_status_and_incidents(client, config, store):
    assert client.get("/api/status").json()["monitors"][0]["status"] == "waiting"
    fail_twice(config, store)
    shop = client.get("/api/status").json()["monitors"][0]
    assert shop["status"] == "down" and shop["pass_rate_24h"] is None  # old checks do not count
    assert client.get("/api/incidents").json()[0]["cause"] == "HTTP 503"


def test_notes(client, config, store):
    fail_twice(config, store)
    url = "/api/incidents/1/notes"
    assert client.post(url, json={"text": "Restarted <b>nginx</b>"}).status_code == 201
    note = client.get("/api/incidents").json()[0]["notes"][-1]
    assert (note["author"], note["text"]) == ("operator", "Restarted <b>nginx</b>")
    assert client.post(url, json={"text": "   "}).status_code == 422
    assert client.post("/api/incidents/99/notes", json={"text": "x"}).status_code == 404
    # What a form on another website could send:
    assert client.post(url, data={"text": "x"}).status_code == 422


def test_unknown_host_header_is_refused(client):
    assert client.get("/api/status", headers={"Host": "evil.example"}).status_code == 400


def test_history_only_for_configured_monitors(client):
    assert client.get("/api/history", params={"monitor": "Shop"}).json()["points"] == []
    assert client.get("/api/history", params={"monitor": "Other"}).status_code == 404


def test_healthz_reports_a_stuck_monitor(client):
    assert client.get("/healthz").status_code == 503  # the runner is not started in this test
    client.app.state.runner.last_run["Shop"] = 9e12
    assert client.get("/healthz").status_code == 200


def test_dashboard_is_served(client):
    assert "Server health monitor" in client.get("/").text
