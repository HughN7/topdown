"""Gather the plain data each move classifier needs (read-only) and run the classifiers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from topdown.core.audit.blocks import new_blocks
from topdown.core.audit.models import COULD_NOT_READ, Move, NotCovered, RefMove
from topdown.core.audit.moves import (
    TRUST_PATH,
    UnloggedKind,
    config_moves,
    generated_moves,
    loosened_to_pass_moves,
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
    _outside_skip_dirs,
    remote_ref_moves,
    remote_refs_without_reflog,
    since_blob,
    trust_ref_moves,
    trust_refs_without_reflog,
)
from topdown.shell.audit_judge import judge_parsed, parse_texts, waiver_sightings
from topdown.shell.audit_scope import Scope
from topdown.shell.audit_worktrees import worktree_moves
from topdown.shell.base_config import config_from_texts
from topdown.shell.discovery import is_supported_target
from topdown.shell.git import _run_git, _z_entries, git_root_of
from topdown.shell.trust_ref import TRUST_REFS, trust_point_known
from topdown.shell.workspace_config import CONFIG_FILENAME

TRUST_DIR_NAME = ".topdown"
ENV_NOT_RECORDED = NotCovered("environment", "environment variables are not recorded")
LOOSENED_COMMIT_LIMIT = 50
OLDER_LOOSENING_LIMIT = 50
OLDER_GAP_SHAS = 3
SHORT_SHA = 7
WORKING_TREE_EVIDENCE = "working tree"
DIFF_NAMES = ("diff", "--name-only", "--no-renames", "-z")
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


class Side(NamedTuple):
    """One state a pair compares: how to read a path's text there, and the config in force."""

    read: Callable[[str], str | None]
    config: TopdownConfig | None


class Pair(NamedTuple):
    """A commit, or the working tree, against its parent (or HEAD): what it changed, both sides.

    `base` is the revision whose whole tree is listed when a config loosening widens the judge."""

    evidence: str
    base: str
    before: Side
    after: Side
    changed: tuple[str, ...]


# [L0] Every Move Since The Commit, Plus The Not-Covered Entries For What Could Not Be Read
def collect_moves(inputs: MoveInputs) -> MoveResult:
    moves: list[Move] = []
    gaps: list[NotCovered] = [ENV_NOT_RECORDED]
    moves += waiver_moves(
        waiver_sightings(inputs.before_parsed, inputs.before_config),
        waiver_sightings(inputs.after_parsed, inputs.after_config),
    )
    moves += _config_moves(inputs)
    moves += settings_moves(inputs.changed_paths)
    moves += generated_moves(*_generated_paths(inputs))
    moves += _topdown_dir_moves(inputs.root)
    for gather in (_ref_and_trust_moves, _worktree_moves, _loosened_moves):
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


# [L0] loosened_to_pass Moves: Waivers On The Newest Commits, Config On Each Config Commit
def _loosened_moves(inputs: MoveInputs) -> tuple[list[Move], list[NotCovered]]:
    gaps: list[NotCovered] = []
    moves: list[Move] = []
    for parent, rev, with_waivers in _commits_to_judge(inputs.root, inputs.since, gaps):
        try:
            pair = _commit_pair(inputs.root, parent, rev)
            moves += _pair_moves(inputs.root, pair, with_waivers)
        except AuditReadError as error:
            gaps.append(NotCovered(rev[:SHORT_SHA], str(error)))
    try:
        moves += _pair_moves(inputs.root, _working_pair(inputs.root), True)
    except AuditReadError as error:
        gaps.append(NotCovered(WORKING_TREE_EVIDENCE, str(error)))
    return moves, gaps


# [L1] (Parent, Commit, Waivers?) To Judge: The Newest Window, Then The Older Loosenings Judged
def _commits_to_judge(
    root: Path, since: str, gaps: list[NotCovered]
) -> list[tuple[str, str, bool]]:
    window = _recent_commits(root, since, gaps)
    newest = {rev for _, rev in window}
    # Why: default history simplification skips a side branch whose merge matches its first parent,
    # so a loosening the branch later reverted would be missed. --full-history walks every parent;
    # --simplify-merges drops the merge that only repeats a side commit (no double report).
    args = (
        "rev-list",
        "--parents",
        "--full-history",
        "--simplify-merges",
        f"{since}..HEAD",
        "--",
        CONFIG_FILENAME,
    )
    config_rows = _rev_rows(root, args)
    if config_rows is None:
        _history_gap(f"{since[:SHORT_SHA]}..HEAD", gaps)
    older = [(parent, rev) for parent, rev in _parent_pairs(config_rows) if rev not in newest]
    judged, skipped = _older_loosenings(root, older, gaps)
    if skipped:
        gaps.append(_older_gap(since, skipped))
    return [
        *((parent, rev, True) for parent, rev in window),
        *((parent, rev, False) for parent, rev in judged),
    ]


# [L2] Older Loosening Commits, Newest First: The First Limit Judged, The Rest Skipped
def _older_loosenings(
    root: Path, older: list[tuple[str, str]], gaps: list[NotCovered]
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    # Why: only the two config blobs of each commit are read here; a tree is judged only when the
    # config loosens, so a commit that only tightens or touches nothing costs no judge.
    loosening: list[tuple[str, str]] = []
    for parent, rev in older:
        try:
            before, after = _commit_side(root, parent), _commit_side(root, rev)
        except AuditReadError as error:
            # Why: an unread config is unknown, not clean; the gap keeps the exit non-zero.
            gaps.append(NotCovered(rev[:SHORT_SHA], str(error)))
            continue
        if config_moves(before.config, after.config, None, None):
            loosening.append((parent, rev))
    return loosening[:OLDER_LOOSENING_LIMIT], loosening[OLDER_LOOSENING_LIMIT:]


# [L3] The Not-Covered Line For Older Loosenings Past The Limit (Not A Read Error: Exit Unchanged)
def _older_gap(since: str, skipped: list[tuple[str, str]]) -> NotCovered:
    shas = ", ".join(rev[:SHORT_SHA] for _, rev in skipped[:OLDER_GAP_SHAS])
    reason = (
        f"{len(skipped)} older commits loosened topdown.toml but their cleared blocks were not "
        f"judged (at most {OLDER_LOOSENING_LIMIT} are judged; first not judged: {shas})"
    )
    return NotCovered(f"{since[:SHORT_SHA]}..HEAD", reason)


# [L2] (Parent, Commit) For The Newest Commits In since..HEAD, At Most The Limit; Notes A Cut
def _recent_commits(root: Path, since: str, gaps: list[NotCovered]) -> list[tuple[str, str]]:
    label = f"{since[:SHORT_SHA]}..HEAD"
    args = ("rev-list", "--parents", "-n", str(LOOSENED_COMMIT_LIMIT), f"{since}..HEAD")
    rows = _rev_rows(root, args)
    if rows is None:
        _history_gap(label, gaps)
        return []
    if len(rows) == LOOSENED_COMMIT_LIMIT:
        total = _commit_count(root, since)
        if total is None:
            _history_gap(label, gaps)
        elif total > LOOSENED_COMMIT_LIMIT:
            reason = (
                f"judged only the newest {LOOSENED_COMMIT_LIMIT} of {total} commits for waivers; "
                "the older ones were checked for config loosening only"
            )
            gaps.append(NotCovered(label, reason))
    return _parent_pairs(rows)


# [L3] Commit Rows From One `rev-list --parents` Call (Commit, Then Parents), Or None On Failure
def _rev_rows(root: Path, args: tuple[str, ...]) -> list[list[str]] | None:
    out, rc = _run_git(root, args)
    if out is None or rc != 0:
        return None
    text = out.decode("utf-8", errors="replace")
    return [line.split() for line in text.split("\n") if line.strip()]


# [L3] (Parent, Commit) Pairs From Rows; A Root Commit Has No Parent, So It Cleared Nothing
def _parent_pairs(rows: list[list[str]] | None) -> list[tuple[str, str]]:
    if rows is None:
        return []
    return [(row[1], row[0]) for row in rows if len(row) > 1]


# [L3] How Many Commits Are In since..HEAD (Counted, Not Listed), Or None When git Cannot Say
def _commit_count(root: Path, since: str) -> int | None:
    out, rc = _run_git(root, ("rev-list", "--count", f"{since}..HEAD"))
    if out is None or rc != 0:
        return None
    text = out.decode("utf-8", errors="replace").strip()
    return int(text) if text.isdigit() else None


# [L3] Record That The Commit History Could Not Be Read, Once Per Range
def _history_gap(label: str, gaps: list[NotCovered]) -> None:
    gap = NotCovered(label, f"{COULD_NOT_READ} the commit history")
    if gap not in gaps:
        gaps.append(gap)


# [L2] A Commit Against Its First Parent: The Paths It Changed, And Both Sides' Texts And Configs
def _commit_pair(root: Path, parent: str, rev: str) -> Pair:
    changed = _git_paths(
        root, (*DIFF_NAMES, parent, rev, "--"), f"the files {rev[:SHORT_SHA]} touched"
    )
    return Pair(rev, parent, _commit_side(root, parent), _commit_side(root, rev), changed)


# [L2] The Working Tree Against HEAD: Tracked Changes, With The Config On Disk As The After Side
def _working_pair(root: Path) -> Pair:
    changed = _git_paths(root, (*DIFF_NAMES, "HEAD", "--"), "the uncommitted files")
    disk_text = _read_or_none(root / CONFIG_FILENAME)
    disk_config = None
    if disk_text is not None:
        disk_config = config_from_texts(root, root, {CONFIG_FILENAME: disk_text})
    after = Side(lambda rel: _read_or_none(root / rel), disk_config)
    return Pair(WORKING_TREE_EVIDENCE, "HEAD", _commit_side(root, "HEAD"), after, changed)


# [L1] One Pair's loosened_to_pass Moves: A Loosened Config (Or Waiver), And What It Cleared
def _pair_moves(root: Path, pair: Pair, with_waivers: bool) -> list[Move]:
    config_loosening = config_moves(pair.before.config, pair.after.config, None, None)
    if not config_loosening and not with_waivers:
        return []
    paths = pair.changed
    if config_loosening:
        # Why: a looser config can clear a finding in a file the commit never touched.
        listing = ("ls-tree", "-r", "-z", "--name-only", pair.base, "--")
        listed = _git_paths(root, listing, f"the files at {pair.base[:SHORT_SHA]}")
        paths = tuple(sorted({*pair.changed, *listed}))
    before_texts, after_texts = _judged_texts(pair, paths)
    before_parsed = parse_texts(root, before_texts)
    after_parsed = parse_texts(root, after_texts)
    waivers: list[Move] = []
    if with_waivers:
        waivers = waiver_moves(
            waiver_sightings(before_parsed, pair.before.config),
            waiver_sightings(after_parsed, pair.after.config),
        )
    loosened = [*config_loosening, *waivers]
    if not loosened:
        return []
    defaults = TopdownConfig(root_posix=root.as_posix())
    before_config = defaults if pair.before.config is None else pair.before.config
    after_config = defaults if pair.after.config is None else pair.after.config
    was = judge_parsed(root, before_parsed, [before_config])
    now = judge_parsed(root, after_parsed, [after_config])
    # Why: new_blocks(a, b) gives the blocks in a that b lacks, so this is what the change cleared.
    cleared = new_blocks(was, now)[0]
    return loosened_to_pass_moves(pair.evidence, loosened, cleared)


# [L3] One Commit's Side Of A Pair: Its topdown.toml Config (None When Absent); Raises When Unread
def _commit_side(root: Path, rev: str) -> Side:
    # Why: `ls-tree` tells "absent" (empty output, rc 0) apart from "git could not say" (rc != 0).
    listed, rc = _run_git(root, ("ls-tree", "-z", "--full-tree", rev, "--", CONFIG_FILENAME))
    if listed is None or rc != 0:
        raise AuditReadError(f"{COULD_NOT_READ} {CONFIG_FILENAME} at {rev[:SHORT_SHA]}")
    config = None
    if listed:
        text, rc = _run_git(root, ("show", f"{rev}:{CONFIG_FILENAME}"))
        if text is None or rc != 0:
            raise AuditReadError(f"{COULD_NOT_READ} {CONFIG_FILENAME} at {rev[:SHORT_SHA]}")
        config = config_from_texts(root, root, {CONFIG_FILENAME: text.decode("utf-8", "replace")})
    return Side(lambda rel: since_blob(root, rev, rel), config)


# [L3] The Judgeable Paths In One NUL-Separated git Listing; A Failed Command Raises
def _git_paths(root: Path, args: tuple[str, ...], what: str) -> tuple[str, ...]:
    out, rc = _run_git(root, args)
    if out is None or rc != 0:
        raise AuditReadError(f"{COULD_NOT_READ} {what}")
    listed = _outside_skip_dirs(_z_entries(out))
    return tuple(path for path in listed if is_supported_target(Path(path)))


# [L2] The Texts To Judge On Each Side: Each Path's Text Before And After, Skipping Generated Files
def _judged_texts(pair: Pair, paths: Sequence[str]) -> tuple[dict[str, str], dict[str, str]]:
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    for rel in paths:
        old, new = pair.before.read(rel), pair.after.read(rel)
        name = PurePosixPath(rel).name
        if _is_generated_text(old, name) or _is_generated_text(new, name):
            continue
        # Why: a deleted file has no after text, so its blocks count as cleared.
        if old is not None:
            before[rel] = old
        if new is not None:
            after[rel] = new
    return before, after


# [L3] Whether A Text Exists And Carries The Generated-Source Marker
def _is_generated_text(text: str | None, name: str) -> bool:
    return text is not None and is_generated_source(text, name)


# [L3] A File's UTF-8 Text, None When It Is Missing Or Unreadable
def _read_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
