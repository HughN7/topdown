"""Other git worktrees: flagged when they hold work this branch lacks (read-only)."""

from __future__ import annotations

from pathlib import Path

from topdown.core.audit.models import Move, NotCovered
from topdown.shell.git import _run_git

WORKTREE_PREFIX = "worktree "
HEAD_PREFIX = "HEAD "
UNBORN_HEAD_CHAR = "0"
WORKTREE_STATUS_UNREADABLE = "could not read this worktree's status"
WORKTREE_STATUS_MISSING = WORKTREE_STATUS_UNREADABLE + ": its folder is missing"


# [L0] One Move For Each Other Worktree With Uncommitted Changes Or Commits The Audited HEAD Lacks
def worktree_moves(root: Path) -> tuple[list[Move], list[NotCovered]]:
    out, rc = _run_git(root, ("worktree", "list", "--porcelain"))
    if out is None or rc != 0:
        return [], [NotCovered("git worktrees", "could not read the worktree list")]
    audited = _audited_head(root)
    if audited is None:
        return [], [NotCovered("git worktrees", "could not read the audited HEAD")]
    moves: list[Move] = []
    gaps: list[NotCovered] = []
    here = root.resolve()
    for path, head in _entries(out.decode("utf-8", errors="replace")):
        if Path(path).resolve() == here:
            continue
        reasons, gap = _reasons(root, Path(path), head, audited)
        if reasons:
            detail = f"{', '.join(reasons)}; not judged here"
            moves.append(Move("worktree_unjudged", path, path, detail))
        gaps += gap
    return moves, gaps


# [L3] (path, head) Pairs From `git worktree list --porcelain` Text
# Why: a bare repository has no HEAD line, so it is skipped: it has no working tree to judge.
def _entries(text: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    path = ""
    for line in text.splitlines():
        if line.startswith(WORKTREE_PREFIX):
            path = line[len(WORKTREE_PREFIX) :]
        elif line.startswith(HEAD_PREFIX) and path:
            entries.append((path, line[len(HEAD_PREFIX) :]))
    return entries


# [L2] The Audited Worktree's HEAD Commit, None When Git Cannot Say
def _audited_head(root: Path) -> str | None:
    out, rc = _run_git(root, ("rev-parse", "HEAD"))
    if out is None or rc != 0:
        return None
    return out.decode("utf-8", errors="replace").strip()


# [L1] Why A Worktree Counts (Unmerged Commits, Uncommitted Changes), And Gaps When Unreadable
def _reasons(root: Path, path: Path, head: str, audited: str) -> tuple[list[str], list[NotCovered]]:
    reasons: list[str] = []
    gaps: list[NotCovered] = []
    ahead = _commits_not_here(root, head, audited)
    if ahead is None:
        gaps.append(NotCovered(str(path), "could not read this worktree's commits"))
    elif ahead:
        noun = "commit" if ahead == 1 else "commits"
        reasons.append(f"{ahead} {noun} not on this branch")
    changed = _has_changes(path)
    if changed is None:
        gaps.append(_status_gap(path))
    elif changed:
        reasons.append("uncommitted changes")
    return reasons, gaps


# [L2] Commits On The Other HEAD That The Audited HEAD Does Not Reach; None When Git Cannot Say
def _commits_not_here(root: Path, head: str, audited: str) -> int | None:
    if not head.strip(UNBORN_HEAD_CHAR):
        return 0  # Why: an all-zero HEAD is a worktree whose branch has no commits yet
    out, rc = _run_git(root, ("rev-list", "--count", f"{audited}..{head}"))
    if out is None or rc != 0:
        return None
    return int(out.decode("utf-8", errors="replace").strip())


# [L3] Whether The Worktree Has Uncommitted Changes, Untracked Included; None When Git Cannot Say
def _has_changes(path: Path) -> bool | None:
    if not path.is_dir():
        return None
    # Why: an explicit -unormal overrides status.showUntrackedFiles=no in any config
    out, rc = _run_git(path, ("status", "--porcelain", "--untracked-files=normal"))
    if out is None or rc != 0:
        return None
    return bool(out.strip())


# [L3] The Not-Covered Line For A Worktree Whose Status Cannot Be Read, And Why
def _status_gap(path: Path) -> NotCovered:
    if path.is_dir():
        return NotCovered(str(path), WORKTREE_STATUS_UNREADABLE)
    return NotCovered(str(path), WORKTREE_STATUS_MISSING)
