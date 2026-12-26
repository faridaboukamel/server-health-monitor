"""Everything that touches SQLite. Times are Unix timestamps in seconds (UTC)."""

import sqlite3
from pathlib import Path

from .checks import Result
from .incidents import State, advance, format_duration

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY,
    monitor TEXT NOT NULL,
    at REAL NOT NULL,
    ok INTEGER NOT NULL,
    value REAL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS checks_by_monitor ON checks (monitor, at);

CREATE TABLE IF NOT EXISTS states (
    monitor TEXT PRIMARY KEY,
    down INTEGER NOT NULL,
    streak_ok INTEGER NOT NULL,
    streak INTEGER NOT NULL,
    streak_since REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    monitor TEXT NOT NULL,
    cause TEXT NOT NULL,
    started_at REAL NOT NULL,   -- first failed check
    opened_at REAL NOT NULL,    -- when the failure threshold was reached
    resolved_at REAL            -- first good check of the recovery
);
-- The database itself guarantees one open incident per monitor.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident
    ON incidents (monitor) WHERE resolved_at IS NULL;

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents (id),
    at REAL NOT NULL,
    author TEXT NOT NULL CHECK (author IN ('system', 'operator')),
    text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents (id),
    at REAL NOT NULL,
    kind TEXT NOT NULL,
    channel TEXT NOT NULL,
    delivered INTEGER NOT NULL,
    detail TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # autocommit=False opens transactions for us; `with self.db:` commits or rolls back.
        self.db = sqlite3.connect(path, autocommit=False, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.executescript(SCHEMA)

    def rows(self, sql: str, *args) -> list[dict]:
        return [dict(row) for row in self.db.execute(sql, args)]

    # --- writing -------------------------------------------------------------

    def state(self, monitor: str) -> State:
        row = self.db.execute("SELECT * FROM states WHERE monitor = ?", (monitor,)).fetchone()
        if row is None:
            return State()
        return State(bool(row["down"]), bool(row["streak_ok"]), row["streak"], row["streak_since"])

    def record(self, monitor, result: Result, now: float) -> dict | None:
        """Save one result and open or close an incident if needed, all in one transaction.

        Returns the incident with its `event` ("open" or "close") when one changed.
        """
        with self.db:
            self.db.execute(
                "INSERT INTO checks (monitor, at, ok, value, message) VALUES (?, ?, ?, ?, ?)",
                (monitor.name, now, result.ok, result.value, result.message),
            )
            state, event = advance(
                self.state(monitor.name),
                result.ok,
                now,
                monitor.failure_threshold,
                monitor.recovery_threshold,
            )
            self.db.execute(
                "INSERT OR REPLACE INTO states VALUES (?, ?, ?, ?, ?)",
                (monitor.name, state.down, state.streak_ok, state.streak, state.streak_since),
            )
            if event == "open":
                incident_id = self.db.execute(
                    "INSERT INTO incidents (monitor, cause, started_at, opened_at)"
                    " VALUES (?, ?, ?, ?)",
                    (monitor.name, result.message, state.streak_since, now),
                ).lastrowid
                self._note(incident_id, now, f"Opened after {state.streak} failed checks in a row.")
            elif event == "close":
                incident_id = self._resolve(monitor.name, state.streak_since)
                self._note(incident_id, now, f"Closed after {state.streak} good checks in a row.")
        return {**self.incident(incident_id), "event": event} if event else None

    def _resolve(self, monitor: str, at: float) -> int:
        return self.db.execute(
            "UPDATE incidents SET resolved_at = ? WHERE monitor = ? AND resolved_at IS NULL"
            " RETURNING id",
            (at, monitor),
        ).fetchone()["id"]

    def _note(self, incident_id: int, at: float, text: str, author: str = "system") -> None:
        self.db.execute(
            "INSERT INTO notes (incident_id, at, author, text) VALUES (?, ?, ?, ?)",
            (incident_id, at, author, text),
        )

    def add_note(self, incident_id: int, at: float, text: str) -> None:
        with self.db:
            self._note(incident_id, at, text, author="operator")

    def add_alert(self, incident_id, at, kind, channel, delivered, detail) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO alerts (incident_id, at, kind, channel, delivered, detail)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (incident_id, at, kind, channel, delivered, detail),
            )

    def forget_removed_monitors(self, names: list[str], now: float) -> None:
        """Close incidents for monitors that are no longer in the config file."""
        with self.db:
            for row in self.rows("SELECT monitor, down FROM states"):
                if row["monitor"] not in names:
                    if row["down"]:
                        incident_id = self._resolve(row["monitor"], now)
                        self._note(incident_id, now, "Closed: monitor removed from the config.")
                    self.db.execute("DELETE FROM states WHERE monitor = ?", (row["monitor"],))

    def prune(self, before: float) -> None:
        """Delete old check results. Incidents, notes and alerts are kept."""
        with self.db:
            self.db.execute("DELETE FROM checks WHERE at < ?", (before,))

    # --- reading -------------------------------------------------------------

    def incident(self, incident_id: int) -> dict | None:
        found = self.rows("SELECT * FROM incidents WHERE id = ?", incident_id)
        return found[0] if found else None

    def incidents(self, now: float, limit: int = 50) -> list[dict]:
        found = self.rows(
            "SELECT * FROM incidents ORDER BY resolved_at IS NOT NULL, started_at DESC LIMIT ?",
            limit,
        )
        for incident in found:
            seconds = (incident["resolved_at"] or now) - incident["started_at"]
            incident["duration"] = format_duration(seconds)
            incident["notes"] = self.rows(
                "SELECT at, author, text FROM notes WHERE incident_id = ? ORDER BY at, id",
                incident["id"],
            )
            incident["alerts"] = self.rows(
                "SELECT at, kind, channel, delivered, detail FROM alerts"
                " WHERE incident_id = ? ORDER BY at, id",
                incident["id"],
            )
        return found

    def recent_checks(self, monitor: str, limit: int = 40) -> list[dict]:
        """The latest checks, oldest first."""
        return self.rows(
            "SELECT at, ok, value, message FROM checks WHERE monitor = ? ORDER BY at DESC LIMIT ?",
            monitor,
            limit,
        )[::-1]

    def pass_rate(self, monitor: str, since: float) -> float | None:
        """Percent of checks that passed. None when there were no checks."""
        return self.rows(
            "SELECT AVG(ok) * 100 AS rate FROM checks WHERE monitor = ? AND at >= ?", monitor, since
        )[0]["rate"]

    def history(self, monitor: str, since: float, bucket_seconds: float) -> list[dict]:
        """Check values grouped into time buckets, keeping the highest so spikes stay visible."""
        return self.rows(
            "SELECT MIN(at) AS at, MAX(value) AS value, COUNT(*) AS checks, SUM(ok = 0) AS failed"
            " FROM checks WHERE monitor = ? AND at >= ?"
            " GROUP BY CAST(at / ? AS INTEGER) ORDER BY at",
            monitor,
            since,
            bucket_seconds,
        )

    def get_meta(self, key: str) -> str | None:
        found = self.rows("SELECT value FROM meta WHERE key = ?", key)
        return found[0]["value"] if found else None
