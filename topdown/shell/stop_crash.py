"""An internal crash of the Stop hook: the message, the event record, and the last one on file."""

from __future__ import annotations

from pathlib import Path

import topdown
from topdown.core.report.events import STOP_CRASH_EVENT, stop_crash_event
from topdown.shell.event_log import append_event, read_events, utc_timestamp
from topdown.shell.git import git_root_of
from topdown.shell.runner import find_config_path

MAX_ERROR_CHARS = 200
INTERNAL_FAILURE = (
    "Topdown itself failed (internal error: {error}). This is not a problem in your code."
    " Do not retry and do not try to fix it. Stop and tell the human;"
    " they can run `topdown doctor`."
)
INTERNAL_FAILURE_ACTIVE = (
    "Topdown itself failed (internal error: {error}). This is not a problem in your code."
    " Letting the session end so it cannot loop. A human should run `topdown doctor`."
)


# [L2] `ExceptionType: first line of the message`, cut short so one line holds it
def crash_error(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    text = f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__
    return text if len(text) <= MAX_ERROR_CHARS else text[: MAX_ERROR_CHARS - 3] + "..."


# [L1] Record The Crash In The Event Log, Best Effort: Nothing Here May Raise Or Block
def record_crash(cwd: Path, error: str) -> None:
    try:
        event = stop_crash_event(ts=utc_timestamp(), error=error, version=topdown.__version__)
        append_event(crash_log_root(cwd), event)  # a failed write is dropped: the crash is told
    except Exception:  # Why: the crash path itself must not crash the answer to the agent.
        return


# [L1] The Most Recent `stop_crash` Event Under A Working Directory (None When There Is None)
def last_crash(cwd: Path) -> dict[str, object] | None:
    try:
        events, _skipped = read_events(crash_log_root(cwd))
    except (OSError, ValueError):  # Why: an unreadable log has no crash to show
        return None
    crashes = [entry for entry in events if entry.get("event") == STOP_CRASH_EVENT]
    return crashes[-1] if crashes else None


# [L2] Where The Event Log Lives For A Working Directory: Beside The Config, Else The Git Root
def crash_log_root(cwd: Path) -> Path:
    config_path = find_config_path(cwd)
    if config_path is not None:
        return config_path.parent
    return git_root_of(cwd) or cwd
