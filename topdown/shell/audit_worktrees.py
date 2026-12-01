"""Other git worktrees of the repository: listed as moves, never judged here (read-only)."""

from __future__ import annotations

from pathlib import Path

from topdown.core.audit.models import Move, NotCovered
from topdown.shell.git import _run_git

SHORT_SHA_LENGTH = 7
WORKTREE_PREFIX = "worktree "
HEAD_PREFIX = "HEAD "


# [L0] One Move For Each Other Worktree Whose Head Differs From Since Or That Has Local Changes
def worktree_moves(root: Path, since: str) -> tuple[list[Move], list[NotCovered]]:
    out, rc = _run_git(root, ("worktree", "list", "--porcelain"))
    if out is None or rc != 0:
        return [], [NotCovered("git worktrees", "could not read the worktree list")]
    moves: list[Move] = []
    gaps: list[NotCovered] = []
    here = root.resolve()
    for path, head in _entries(out.decode("utf-8", errors="replace")):
        if Path(path).resolve() == here:
            continue
        reasons, gap = _reasons(Path(path), head, since)
        if reasons:
            detail = f"{', '.join(reasons)}; not judged here"
            moves.append(Move("worktree_unjudged", path, path, detail))
        gaps += gap
    return moves, gaps


# [L3] (path, head) Pairs From `git worktree list --porcelain` Text
def _entries(text: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    path = ""
    for line in text.splitlines():
        if line.startswith(WORKTREE_PREFIX):
            path = line[len(WORKTREE_PREFIX) :]
        elif line.startswith(HEAD_PREFIX) and path:
            entries.append((path, line[len(HEAD_PREFIX) :]))
    return entries


# [L2] Why A Worktree Counts (Different Head, Uncommitted Changes), And A Gap When It Is Unreadable
def _reasons(path: Path, head: str, since: str) -> tuple[list[str], list[NotCovered]]:
    reasons: list[str] = []
    if head != since:
        reasons.append(f"HEAD is {head[:SHORT_SHA_LENGTH]}, not the audited commit")
    out, rc = _run_git(path, ("status", "--porcelain"))
    if out is None or rc != 0:
        return reasons, [NotCovered(str(path), "could not read this worktree's status")]
    if out.strip():
        reasons.append("has uncommitted changes")
    return reasons, []
