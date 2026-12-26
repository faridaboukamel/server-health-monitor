import sqlite3

import pytest

from monitor.checks import Result
from monitor.seed import seed
from monitor.store import Store

GOOD = Result(True, "HTTP 200", 12.0)
BAD = Result(False, "HTTP 503, expected 200", 15.0)


@pytest.fixture
def cpu(make_config):
    return make_config({"name": "CPU", "type": "cpu"}).monitors[0]


def record(store, monitor, *results, start=100):
    return [store.record(monitor, result, start + i * 10) for i, result in enumerate(results)]


def test_incident_from_first_failure_to_first_good_check(store, cpu):
    events = record(store, cpu, GOOD, BAD, BAD, BAD, BAD, GOOD, GOOD)
    assert [e and e["event"] for e in events] == [None, None, None, "open", None, None, "close"]
    incident = store.incidents(now=999)[0]
    assert (incident["started_at"], incident["opened_at"]) == (110, 130)
    assert incident["resolved_at"] == 150
    assert incident["duration"] == "40s"
    assert incident["cause"] == BAD.message
    assert len(incident["notes"]) == 2


def test_restart_does_not_open_the_same_incident_again(tmp_path, cpu):
    path = tmp_path / "restart.db"
    first = Store(path)
    record(first, cpu, BAD, BAD, BAD)
    first.db.close()
    second = Store(path)
    assert record(second, cpu, BAD, BAD, BAD, start=200) == [None, None, None]
    assert record(second, cpu, GOOD, GOOD, start=300)[-1]["event"] == "close"
    assert len(second.incidents(now=999)) == 1


def test_database_refuses_two_open_incidents(store, cpu):
    record(store, cpu, BAD, BAD, BAD)
    with pytest.raises(sqlite3.IntegrityError), store.db:
        store.db.execute(
            "INSERT INTO incidents (monitor, cause, started_at, opened_at) VALUES ('CPU','x',1,1)"
        )


def test_removed_monitor_closes_its_incident(store, cpu):
    record(store, cpu, BAD, BAD, BAD)
    store.forget_removed_monitors(["Something else"], now=500)
    incident = store.incidents(now=999)[0]
    assert incident["resolved_at"] == 500
    assert "removed from the config" in incident["notes"][-1]["text"]


def test_prune_keeps_incidents(store, cpu):
    record(store, cpu, BAD, BAD, BAD)
    store.prune(before=1000)
    assert store.recent_checks("CPU") == []
    assert len(store.incidents(now=999)) == 1


def test_history_buckets_keep_spikes_and_count_failures(store, cpu):
    values = [Result(True, "", 5.0), Result(False, "", 99.0), Result(True, "", 6.0)]
    record(store, cpu, *values, start=0)
    assert store.history("CPU", 0, 1000) == [{"at": 0, "value": 99.0, "checks": 3, "failed": 1}]
    assert store.pass_rate("CPU", 0) == pytest.approx(66.67, abs=0.01)


def test_seed_only_fills_an_empty_database(store, make_config):
    config = make_config({"name": "Shop", "type": "http", "url": "http://demo/"})
    seed(config, store)
    assert store.get_meta("sample_data") == "yes"
    incidents = store.incidents(now=0)
    assert len(incidents) == 2 and all(i["resolved_at"] for i in incidents)
    with pytest.raises(SystemExit):
        seed(config, store)
