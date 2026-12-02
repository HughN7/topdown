"""Stop reach: files git does not report but the edit hook blocked this session, and the lines
that name what the Stop check could not look at (a submodule, a path outside every repository).

Git lists changed files of one repository. The event log lists every edit the hook blocked, in any
checkout of it: a git-ignored file, a nested `.git` folder, a sibling `git worktree`. Stop judges
those paths again, so a blocked edit is never lost just because git cannot see it.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.event_log import read_events
from topdown.shell.git import run_git

EDIT, STOP, BLOCKED = "edit", "stop", "blocked"
OUTSIDE_LINE = (
    "Topdown stop check: could not check {path}: the edit hook blocked it this session, but it is"
    " outside every git checkout of this repository. Run `topdown check` on it."
)
SUBMODULE_LINE = (
    "Topdown stop check: submodule {path} changed, not checked. Run `topdown check` inside it."
)
UNREACHED_LINE = "Topdown stop check: could not check {names} in {root}: {reason}."


class Reach(NamedTuple):
    """Blocked files to judge again: in the session's repo, in sibling checkouts, and named gaps."""

    here: frozenset[Path] = frozenset()
    elsewhere: tuple[tuple[Path, frozenset[Path]], ...] = ()
    lines: tuple[str, ...] = ()


# [L0] The Hook-Blocked Files Still On Disk, Sorted Into This Repo, Sibling Checkouts, And Gaps
def reached(root: Path, log_root: Path, session: str = "") -> Reach:
    checkouts = checkout_roots(root)
    here: set[Path] = set()
    elsewhere: dict[Path, set[Path]] = {}
    lines: list[str] = []
    for path in blocked_paths(log_root, checkouts, session):
        if spec_for_path(str(path)) is None and not is_svelte_path(str(path)):
            continue
        holders = [checkout for checkout in checkouts if path.is_relative_to(checkout)]
        owner = max(holders, key=lambda checkout: len(checkout.parts), default=None)
        if owner is None:
            lines.append(OUTSIDE_LINE.format(path=path))
        elif owner == root:
            here.add(path)
        else:
            elsewhere.setdefault(owner, set()).add(path)
    groups = tuple((owner, frozenset(files)) for owner, files in sorted(elsewhere.items()))
    return Reach(frozenset(here), groups, (*lines, *submodule_lines(root)))


# [L1] Every Checkout Of The Repository (Main And `git worktree add` Ones), Resolved, Root Included
def checkout_roots(root: Path) -> tuple[Path, ...]:
    out, code = run_git(root, ("worktree", "list", "--porcelain"))
    if out is None or code != 0:
        return (root,)
    found = {root}
    for line in out.decode("utf-8", errors="replace").splitlines():
        if line.startswith("worktree "):
            found.add(Path(line[len("worktree ") :]).resolve())
    return tuple(sorted(found))


# [L1] Files Whose Latest Logged Edit Was Blocked Since The Last Stop That Did Not Block
def blocked_paths(log_root: Path, checkouts: Iterable[Path], session: str = "") -> list[Path]:
    paths: dict[Path, None] = {}
    for other in dict.fromkeys([log_root, *checkouts]):
        found = _blocked_in(other, session, current=other == log_root)
        paths.update(dict.fromkeys(found))
    return list(paths)


# [L2] One Line Per Submodule With Changes: Its Files Are Another Repository, So Not Judged Here
def submodule_lines(root: Path) -> tuple[str, ...]:
    out, code = run_git(root, ("submodule", "status"))
    if out is None or code != 0:
        return ()
    lines: list[str] = []
    for row in out.decode("utf-8", errors="replace").splitlines():
        parts = row.split()
        if len(parts) < 2 or row.startswith("-"):  # '-' is a submodule that was never checked out
            continue
        dirty, dirty_code = run_git(root, ("status", "--porcelain", "--", parts[1]))
        if dirty_code == 0 and dirty:
            lines.append(SUBMODULE_LINE.format(path=parts[1]))
    return tuple(lines)


# [L2] The Blocked Edit Files Of One Log Still On Disk, Newer Than Its Last Clear Stop
def _blocked_in(log_root: Path, session: str, *, current: bool) -> list[Path]:
    try:
        events, _ = read_events(log_root)
    except (OSError, ValueError):  # Why: an unreadable log remembers nothing; Stop must still run
        return []
    since = _last_clear_stop(events, session)
    # Why: a matching session id is the only way into another checkout's log; without a pair of
    # ids the current checkout's log is read by time alone (parallel agents never block each other).
    mine = [event for event in events if _same_session(event, session, current=current)]
    found = (_blocked_edit(event, since, log_root) for event in mine)
    return [path for path in found if path is not None and path.is_file()]


# [L3] Whether An Event Belongs To This Stop's Session (No Id On Either Side: Only The Current Log)
def _same_session(event: dict[str, object], session: str, *, current: bool) -> bool:
    logged = event.get("session")
    if session and isinstance(logged, str) and logged:
        return logged == session
    return current


# [L3] The Timestamp After Which Edits Count: This Session's Latest Stop Without A Block ("" = All)
def _last_clear_stop(events: Iterable[dict[str, object]], session: str) -> str:
    since = ""
    for event in events:
        stamp = event.get("ts")
        if (
            event.get("event") == STOP
            and event.get("outcome") != BLOCKED
            and isinstance(stamp, str)
            and (event.get("session") or "") == session
        ):
            since = max(since, stamp)
    return since


# [L3] The File Of A Blocked Edit Event Newer Than SINCE, Anchored At The Log's Config Root
def _blocked_edit(event: dict[str, object], since: str, log_root: Path) -> Path | None:
    stamp, name = event.get("ts"), event.get("file")
    if event.get("event") != EDIT or event.get("outcome") != BLOCKED:
        return None
    if not isinstance(stamp, str) or not isinstance(name, str) or stamp < since:
        return None
    return (log_root / name).resolve()
