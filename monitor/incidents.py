"""The rule that decides when an incident opens and closes.

This is plain logic with no database, clock or network, so every case can be tested directly.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class State:
    """What we remember about a monitor between checks."""

    down: bool = False  # True while an incident is open
    streak_ok: bool = True  # was the latest run of identical results good or bad?
    streak: int = 0  # how many of them in a row
    streak_since: float = 0.0  # when that run started


def advance(
    state: State, ok: bool, now: float, failure_threshold: int, recovery_threshold: int
) -> tuple[State, Literal["open", "close"] | None]:
    """Add one check result. Returns the new state and what to do, if anything."""
    if state.streak and ok == state.streak_ok:
        streak, since = state.streak + 1, state.streak_since
    else:
        streak, since = 1, now

    if not ok and not state.down and streak >= failure_threshold:
        return State(True, ok, streak, since), "open"
    if ok and state.down and streak >= recovery_threshold:
        return State(False, ok, streak, since), "close"
    return State(state.down, ok, streak, since), None


def status_label(state: State) -> str:
    if state.streak == 0:
        return "waiting"
    if state.down:
        return "recovering" if state.streak_ok else "down"
    return "up" if state.streak_ok else "failing"


def format_duration(seconds: float) -> str:
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    if seconds < 86400:
        return f"{seconds // 3600}h {seconds % 3600 // 60}m"
    return f"{seconds // 86400}d {seconds % 86400 // 3600}h"
