"""How long one git call may take: long for `check` and `audit`, a shared wall clock in hooks."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

GIT_TIMEOUT_SECONDS = 30
HARNESS_HOOK_TIMEOUT_SECONDS = 15  # Why: the "timeout" the harness hook entries carry
HOOK_PRINT_MARGIN_SECONDS = 3  # Why: time left to print a verdict before the harness kills us
HOOK_WALL_CLOCK_SECONDS = HARNESS_HOOK_TIMEOUT_SECONDS - HOOK_PRINT_MARGIN_SECONDS
_HOOK_END: ContextVar[float | None] = ContextVar("git_hook_end", default=None)
_STALLED_AFTER: list[float] = []  # Why: one process, one run; emptied by clear_git_stall


# [L0] Within The Block, Every Git Call Shares One Wall Clock That Ends before The Harness Kill
@contextmanager
def hook_git_deadline() -> Iterator[None]:
    clear_git_stall()
    token = _HOOK_END.set(monotonic() + HOOK_WALL_CLOCK_SECONDS)
    try:
        yield
    finally:
        _HOOK_END.reset(token)


# [L1] Seconds The Next Git Call May Take (0.0 When The Hook Has No Time Left, So git is not run)
def git_call_seconds() -> float:
    hook_end = _HOOK_END.get()
    if hook_end is None:
        return float(GIT_TIMEOUT_SECONDS)
    return max(0.0, min(float(GIT_TIMEOUT_SECONDS), hook_end - monotonic()))


# [L3] Remember That Git Did Not Answer In Time (The First Wait Is The One Named)
def note_git_stall(seconds: float) -> None:
    if not _STALLED_AFTER:
        _STALLED_AFTER.append(seconds if seconds > 0 else float(HOOK_WALL_CLOCK_SECONDS))


# [L3] Forget An Earlier Stall (A New Run Starts)
def clear_git_stall() -> None:
    _STALLED_AFTER.clear()


# [L3] Whether A Git Call Ran Out Of Time Since The Last clear_git_stall
def git_stalled() -> bool:
    return bool(_STALLED_AFTER)


# [L3] The Named Cause For A Stalled Git ("git did not respond within 12 s")
def git_stall_text() -> str:
    seconds = _STALLED_AFTER[0] if _STALLED_AFTER else float(GIT_TIMEOUT_SECONDS)
    return f"git did not respond within {max(1, round(seconds))} s"
