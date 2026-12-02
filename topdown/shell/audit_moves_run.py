"""Gather the plain data each move classifier needs (read-only) and run the classifiers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from topdown.core.audit.models import Move, NotCovered, RefMove
from topdown.core.audit.moves import (
    TRUST_PATH,
    UnloggedKind,
    config_moves,
    generated_moves,
    ref_moves,
    settings_moves,
    trust_moves,
    unlogged_ref_gap,
    waiver_moves,
)
from topdown.core.config import TopdownConfig
from topdown.core.generated import is_generated_source
from topdown.core.models import ParsedFile
from topdown.shell.audit_git import (
    AuditReadError,
    remote_ref_moves,
    remote_refs_without_reflog,
    since_blob,
    trust_ref_moves,
    trust_refs_without_reflog,
)
from topdown.shell.audit_judge import waiver_sightings
from topdown.shell.audit_scope import Scope
from topdown.shell.audit_worktrees import worktree_moves
from topdown.shell.git import git_root_of
from topdown.shell.trust_ref import TRUST_REFS, trust_point_known
from topdown.shell.workspace_config import CONFIG_FILENAME

TRUST_DIR_NAME = ".topdown"
ENV_NOT_RECORDED = NotCovered("environment", "environment variables are not recorded")
REMOTE_UNLOGGED = UnloggedKind(
    "refs/remotes", "remote ref", "git logs a remote branch only once a fetch moves it"
)
TRUST_UNLOGGED = UnloggedKind(
    TRUST_REFS,
    "trust ref",
    "git does not log refs/topdown/ by default; the trust file diff is the other check",
)


class MoveInputs(NamedTuple):
    """Everything the moves are computed from: configs at since and now, parsed texts, scope."""

    root: Path
    since: str
    before_config: TopdownConfig | None
    after_config: TopdownConfig | None
    before_parsed: Mapping[str, ParsedFile]
    after_parsed: Mapping[str, ParsedFile]
    scope: Scope
    changed_paths: tuple[str, ...]


class MoveResult(NamedTuple):
    moves: tuple[Move, ...]
    not_covered: tuple[NotCovered, ...]


# [L0] Every Move Since The Commit, Plus The Not-Covered Entries For What Could Not Be Read
def collect_moves(inputs: MoveInputs) -> MoveResult:
    moves: list[Move] = []
    gaps: list[NotCovered] = [ENV_NOT_RECORDED]
    moves += waiver_moves(
        waiver_sightings(inputs.before_parsed), waiver_sightings(inputs.after_parsed)
    )
    moves += _config_moves(inputs)
    moves += settings_moves(inputs.changed_paths)
    moves += generated_moves(*_generated_paths(inputs))
    moves += _topdown_dir_moves(inputs.root)
    for gather in (_ref_and_trust_moves, _worktree_moves):
        found, missing = gather(inputs)
        moves += found
        gaps += missing
    return MoveResult(tuple(moves), tuple(gaps))


# [L1] Config Loosened Or Deleted: The Config At Since Against The One On Disk
def _config_moves(inputs: MoveInputs) -> list[Move]:
    before_text = since_blob(inputs.root, inputs.since, CONFIG_FILENAME)
    return config_moves(
        inputs.before_config,
        inputs.after_config,
        before_text,
        _read_or_none(inputs.root / CONFIG_FILENAME),
    )


# [L1] Generated-Marker Paths At Since And Now (Over The Files Marked Now)
def _generated_paths(inputs: MoveInputs) -> tuple[list[str], list[str]]:
    before: list[str] = []
    for rel in inputs.scope.generated:
        text = since_blob(inputs.root, inputs.since, rel)
        if text is not None and is_generated_source(text, PurePosixPath(rel).name):
            before.append(rel)
    return before, list(inputs.scope.generated)


# [L1] `.topdown/` Gone While A Trust Point Is Known
def _topdown_dir_moves(root: Path) -> list[Move]:
    if (root / TRUST_DIR_NAME).is_dir() or not trust_point_known(root):
        return []
    detail = ".topdown/ is missing although a trust point was recorded for this repository"
    return [Move("topdown_dir_deleted", TRUST_DIR_NAME, TRUST_DIR_NAME, detail)]


# [L1] Remote-Ref And Trust Moves; A Reflog Git Cannot Give Is Reported, Never Read As Clean
def _ref_and_trust_moves(inputs: MoveInputs) -> tuple[list[Move], list[NotCovered]]:
    gaps: list[NotCovered] = []
    remote = _reflog(lambda: remote_ref_moves(inputs.root, inputs.since), "refs/remotes", gaps)
    trust = _reflog(lambda: trust_ref_moves(inputs.root, inputs.since), "refs/topdown/trust", gaps)
    gaps += _unlogged_gaps(remote_refs_without_reflog, inputs.root, REMOTE_UNLOGGED)
    gaps += _unlogged_gaps(trust_refs_without_reflog, inputs.root, TRUST_UNLOGGED)
    before_trust = since_blob(inputs.root, inputs.since, TRUST_PATH)
    after_trust = _read_or_none(inputs.root / TRUST_PATH)
    moves = ref_moves(remote) + trust_moves(before_trust, after_trust, trust)
    return moves, gaps


# [L2] One Reflog Read; A Failure Becomes A Not-Covered Entry And An Empty List
def _reflog(read: Callable[[], list[RefMove]], label: str, gaps: list[NotCovered]) -> list[RefMove]:
    try:
        return read()
    except AuditReadError as error:
        gaps.append(NotCovered(label, f"could not read the ref history: {error}"))
        return []


# [L2] Refs With No Reflog File As One Named, Non-Failing Not-Covered Entry For Their Namespace
# Why: the reflog read of the same prefix runs first and names any failure. It makes the same git
# calls, so a failure here is that one again; adding it a second time would repeat the line.
def _unlogged_gaps(
    read: Callable[[Path], list[str]], root: Path, kind: UnloggedKind
) -> list[NotCovered]:
    try:
        refs = read(root)
    except AuditReadError:
        return []
    gap = unlogged_ref_gap(kind, refs)
    return [] if gap is None else [gap]


# [L1] Other Worktrees With Uncommitted Changes Or Commits The Audited HEAD Lacks (Not Judged)
def _worktree_moves(inputs: MoveInputs) -> tuple[list[Move], list[NotCovered]]:
    top = git_root_of(inputs.root) or inputs.root
    return worktree_moves(top)


# [L3] A File's UTF-8 Text, None When It Is Missing Or Unreadable
def _read_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
