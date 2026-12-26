"""Fill an empty database with made-up history, so the dashboard has something to show.

The numbers are invented. The dashboard shows a banner whenever this data is present.
"""

import math
import random
import time

from .checks import Result
from .config import Config
from .store import Store

STEP_SECONDS = 60
HOURS = 24
TYPICAL = {"http": 120, "tls": 60, "disk": 46, "memory": 58, "cpu": 22}
# (check type, minutes ago it began, minutes it lasted, message, value, note)
OUTAGES = [
    ("http", 1130, 14, "HTTP 503, expected 200", 95, "Sample note: a deploy failed; rolled back."),
    (
        "cpu",
        610,
        9,
        "98.2% used, limit 95%",
        98.2,
        "Sample note: backup and report jobs overlapped.",
    ),
    ("http", 205, 6, "Slow: 2840 ms, limit 1000 ms", 2840, "Sample note: slow query, index added."),
]


def seed(config: Config, store: Store) -> None:
    if store.rows("SELECT 1 FROM checks LIMIT 1"):
        raise SystemExit("The database already has data. Sample data only goes into an empty one.")
    rng = random.Random(8)
    now = time.time()
    with store.db:
        store.db.execute("INSERT INTO meta VALUES ('sample_data', 'yes')")
    for monitor in config.monitors:
        for minute in range(HOURS * 60, 0, -1):
            at = now - minute * STEP_SECONDS
            wave = 1 + 0.15 * math.sin(minute / 90) + rng.uniform(-0.1, 0.1)
            value = TYPICAL[monitor.type] * (wave if monitor.type != "disk" else 1)
            if monitor.type == "tls":
                value = TYPICAL["tls"] + minute / 1440
            result = Result(True, "Sample data", value)
            note = None
            for kind, began, lasted, message, bad_value, text in OUTAGES:
                if kind == monitor.type and began - lasted < minute <= began:
                    result, note = Result(False, message, bad_value), text
            incident = store.record(monitor, result, at)
            if incident and incident["event"] == "open":
                store.add_note(incident["id"], at + 60, note)
