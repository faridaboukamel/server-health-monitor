import pytest

from monitor.incidents import State, advance, format_duration, status_label


def play(results: str):
    """Feed in results such as 'x' (failed) and '.' (good), one per second."""
    state, events = State(), []
    for second, result in enumerate(results, start=1):
        state, event = advance(state, result == ".", second, 3, 2)
        if event:
            events.append((second, event))
    return state, events


@pytest.mark.parametrize(
    "results, expected",
    [
        ("..xx..", []),  # two failures are not enough
        ("xx.xx.xx.", []),  # they must be in a row
        ("..xxx", [(5, "open")]),
        ("xxxxxxxx", [(3, "open")]),  # one alert, not one per failure
        ("xxx.x.x", [(3, "open")]),  # one good check does not close it
        ("xxx..", [(3, "open"), (5, "close")]),
        ("xxx..xxx..", [(3, "open"), (5, "close"), (8, "open"), (10, "close")]),
    ],
)
def test_when_incidents_open_and_close(results, expected):
    assert play(results)[1] == expected


def test_streak_remembers_when_the_trouble_began():
    state, _ = play("..xxx")
    assert state.streak_since == 3


@pytest.mark.parametrize(
    "results, label",
    [("", "waiting"), (".", "up"), ("x", "failing"), ("xxx", "down"), ("xxx.", "recovering")],
)
def test_status_labels(results, label):
    assert status_label(play(results)[0]) == label


@pytest.mark.parametrize(
    "seconds, text", [(9.6, "10s"), (59.7, "1m 0s"), (3700, "1h 1m"), (90000, "1d 1h")]
)
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text
