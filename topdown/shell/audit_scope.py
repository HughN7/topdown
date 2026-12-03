"""Which audited files get judged, and the reason for every one that does not (read-only)."""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from topdown.core.audit.models import COULD_NOT_READ, NotCovered, unsupported_reason
from topdown.core.config import TopdownConfig
from topdown.core.generated import is_generated_source
from topdown.core.report.events import EDIT_EVENT
from topdown.shell.audit_git import (
    AuditFileSet,
    AuditReadError,
    _committer_time,
    _outside_skip_dirs,
    read_at_since,
)
from topdown.shell.base_config import config_from_texts
from topdown.shell.discovery import (
    describe_file_extension,
    is_skipped_dir_name,
    is_supported_target,
)
from topdown.shell.event_log import LOG_DIR, LOG_FILE, read_events
from topdown.shell.git import _run_git, _z_entries
from topdown.shell.hook_basis import is_excluded
from topdown.shell.workspace_config import CONFIG_FILENAME

TOPDOWN_STATE_DIR = ".topdown"
SHORT_SHA = 7
FILE_UNREADABLE = COULD_NOT_READ + " the file: {error}"
MTIME_LIMIT_REASON = (
    "git-ignored files are judged by modification time: changed after the commit counts as new, "
    "older counts as pre-existing (a modification time can be set by hand, or kept by a copy)"
)
PRE_EXISTING_REASON = "judged as pre-existing by modification time ({count})"
LAYER_LIMIT_REASON = (
    "CANON-02/layer-import is checked by `topdown check .` / `--changed` only, "
    "not by the audit or hooks"
)
# Why: the event log is forgeable local text; a log this large is skipped, never read whole.
EVENT_LOG_LIMIT_BYTES = 32 * 1024 * 1024
COMMIT_TIME_UNREAD = (
    f"{COULD_NOT_READ} the commit time; git-ignored and untracked files count as new"
)


class Scope(NamedTuple):
    """`texts` are the judged files (repo-relative path to disk text); `generated` the supported
    files carrying a generated marker now; `not_covered` everything no check judged."""

    texts: dict[str, str]
    generated: tuple[str, ...]
    not_covered: tuple[NotCovered, ...]


class Aging(NamedTuple):
    """`pre_existing` are the git-ignored files last changed at or before the
    since commit; `not_covered` holds the modification-time limit, or the commit-time failure."""

    pre_existing: frozenset[str]
    not_covered: tuple[NotCovered, ...]


# [L0] Split Every Audited Path Into Judged Files And Not-Covered Entries With A Reason
def classify_files(root: Path, files: AuditFileSet, configs: Sequence[TopdownConfig]) -> Scope:
    nested = frozenset(files.nested)
    every = sorted({*files.changed, *files.untracked, *files.ignored, *nested})
    texts: dict[str, str] = {}
    generated: list[str] = []
    skipped: list[NotCovered] = [
        NotCovered("(audit)", f"{COULD_NOT_READ}: {reason}") for reason in files.unreadable
    ]
    for rel in every:
        if _is_state_path(rel):
            continue
        reason = _reason_not_judged(root, rel, rel in nested, configs)
        if reason is None:
            reason = _read_into(root, rel, texts, generated)
        if reason is not None:
            skipped.append(NotCovered(rel, reason))
    return Scope(texts, tuple(generated), tuple(skipped))


# [L0] Split The Git-Ignored Files Into Pre-Existing And New, With The Notice
def age_loose_files(root: Path, files: AuditFileSet, since: str) -> Aging:
    loose = tuple(rel for rel in files.ignored if not _is_state_path(rel))
    if not loose:
        return Aging(frozenset(), ())
    try:
        stamp = _committer_time(root, since)
    except AuditReadError:
        return Aging(frozenset(), (NotCovered("(audit)", COMMIT_TIME_UNREAD),))
    by_time = frozenset(rel for rel in loose if _modified_at(root, rel) <= stamp)
    pre_existing = by_time - _edited_after(root, by_time, stamp)
    return Aging(pre_existing, (NotCovered("(audit)", MTIME_LIMIT_REASON),))


# [L1] The Files Of `paths` With An Edit Event After `stamp` In The Event Log (It Only Adds)
# Why: a modification time can be set back by hand; the log is local text and can be forged too,
# so it may only move a file from "pre-existing" to "new" (an exit 2), never the other way. A
# missing, corrupt, unreadable or huge log names no file, which is today's result.
def _edited_after(root: Path, paths: frozenset[str], stamp: int) -> frozenset[str]:
    if not paths:
        return frozenset()
    log_path = root / LOG_DIR / LOG_FILE
    try:
        if log_path.stat().st_size > EVENT_LOG_LIMIT_BYTES:
            return frozenset()
        events, _skipped = read_events(root)
    except (OSError, ValueError):
        return frozenset()
    edited = {
        event["file"]
        for event in events
        if event.get("event") == EDIT_EVENT
        and isinstance(event.get("file"), str)
        and _logged_after(event.get("ts"), stamp)
    }
    return paths & edited


# [L3] Whether A Logged Timestamp Is A Readable ISO Time Later Than `stamp` (Unix Seconds)
def _logged_after(logged: object, stamp: int) -> bool:
    if not isinstance(logged, str):
        return False
    try:
        moment = datetime.fromisoformat(logged)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.timestamp() > stamp
    except (ValueError, OverflowError, OSError):
        return False


# [L1] One Not-Covered Entry Per Pre-Existing Loose File That Holds Blocks, With Its Block Count
def pre_existing_block_notes(
    pre_existing: frozenset[str], block_counts: dict[str, int]
) -> tuple[NotCovered, ...]:
    notes = []
    for rel in sorted(pre_existing):
        count = block_counts.get(rel, 0)
        if count:
            label = f"{count} block" if count == 1 else f"{count} blocks"
            notes.append(NotCovered(rel, PRE_EXISTING_REASON.format(count=label)))
    return tuple(notes)


# [L1] The Layer-Import Limit When Any Config Declares Layers Or Forbidden Edges, Else Nothing
def layer_limit_notes(configs: Sequence[TopdownConfig]) -> tuple[NotCovered, ...]:
    if any(config.boundaries.layers or config.boundaries.forbid for config in configs):
        return (NotCovered("(audit)", LAYER_LIMIT_REASON),)
    return ()


# [L1] The Scope Without Pre-Existing Loose Files' Generated Markers (Only A New Marker Is A Move)
def without_pre_existing_generated(scope: Scope, pre_existing: frozenset[str]) -> Scope:
    kept = tuple(rel for rel in scope.generated if rel not in pre_existing)
    return Scope(scope.texts, kept, scope.not_covered)


# [L3] Whether A Path Is One Of Topdown's Own State Files (Inside `.topdown/`, Not Source Code)
def _is_state_path(rel: str) -> bool:
    if PurePosixPath(rel).parts[:1] != (TOPDOWN_STATE_DIR,):
        return False
    return not is_supported_target(Path(rel))


# [L3] A File's Modification Time In Unix Seconds; Infinity When Unreadable (So It Counts As New)
def _modified_at(root: Path, rel: str) -> float:
    try:
        return (root / rel).stat().st_mtime
    except OSError:
        return math.inf


# [L2] Why A Path Is Not Judged Before Its Text Is Read, Or None When It Should Be Read
def _reason_not_judged(
    root: Path, rel: str, in_nested_repo: bool, configs: Sequence[TopdownConfig]
) -> str | None:
    posix = PurePosixPath(rel)
    if any(is_skipped_dir_name(part) for part in posix.parts[:-1]):
        return "inside a directory Topdown skips (virtualenv, node_modules and the like)"
    if not is_supported_target(Path(rel)):
        return unsupported_reason(describe_file_extension(Path(rel)))
    if in_nested_repo and _own_config_above(root, posix) is not None:
        return f"inside a nested repository with its own {CONFIG_FILENAME}"
    if all(is_excluded(rel, config) for config in configs):
        return "excluded by exclude_dirs in the config"
    return None


# [L3] The Nested Repository's Own Config File Above A Path (Below Root), Else None
def _own_config_above(root: Path, posix: PurePosixPath) -> Path | None:
    for parent in posix.parents:
        if str(parent) == ".":
            return None
        if (root / parent / ".git").exists():
            candidate = root / parent / CONFIG_FILENAME
            return candidate if candidate.is_file() else None
    return None


# [L2] Judge One Readable File (Fills `texts`, Or `generated`), Else Return Why It Is Not Covered
def _read_into(root: Path, rel: str, texts: dict[str, str], generated: list[str]) -> str | None:
    text, problem = _read_text(root, rel)
    if text is None:
        return problem
    if is_generated_source(text, PurePosixPath(rel).name):
        generated.append(rel)
        return "generated file (marker or generated file name)"
    texts[rel] = text
    return None


# [L3] A File's UTF-8 Text And None, Or None And The Reason It Could Not Be Read
def _read_text(root: Path, rel: str) -> tuple[str | None, str | None]:
    try:
        return (root / rel).read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as error:
        return None, FILE_UNREADABLE.format(error=type(error).__name__)


# [L2] Every Nested topdown.toml (Not The Root's) Tracked At Since Or On Disk, Outside Skip Dirs
# Why: a package's own config is compared like the root's; a listing git cannot give is named.
def nested_config_paths(root: Path, since: str) -> tuple[list[str], list[NotCovered]]:
    gaps: list[NotCovered] = []
    try:
        listed = _listed_at_since(root, since)
    except AuditReadError as error:
        listed = []
        gaps.append(NotCovered("(audit)", str(error)))
    found = sorted({*listed, *_disk_config_paths(root)})
    nested = [
        path
        for path in found
        if path != CONFIG_FILENAME and PurePosixPath(path).name == CONFIG_FILENAME
    ]
    return nested, gaps


# [L2] A Nested Config's Effective Config At Since And Now, And Whether Its File Was Deleted
def nested_endpoints(
    root: Path, since: str, rel: str
) -> tuple[TopdownConfig | None, TopdownConfig | None, bool]:
    before = _chain_texts(rel, lambda key: read_at_since(root, since, key))
    after = _chain_texts(rel, lambda key: read_disk_text(root / key, key))
    folder = root / PurePosixPath(rel).parent
    before_cfg = config_from_texts(folder, root, before)
    after_cfg = config_from_texts(folder, root, after)
    return before_cfg, after_cfg, rel in before and rel not in after


# [L3] topdown.toml Texts Of A Config's Folder And Each Ancestor, Keyed By Git-Root-Relative Path
def _chain_texts(rel: str, read: Callable[[str], str | None]) -> dict[str, str]:
    parts = PurePosixPath(rel).parent.parts
    texts: dict[str, str] = {}
    for count in range(len(parts), -1, -1):
        key = "/".join([*parts[:count], CONFIG_FILENAME])
        text = read(key)
        if text is not None:
            texts[key] = text
    return texts


# [L3] The Nested topdown.toml Paths git lists at a commit; a failed listing raises
def _listed_at_since(root: Path, since: str) -> list[str]:
    out, rc = _run_git(root, ("ls-tree", "-r", "-z", "--full-tree", "--name-only", since))
    if out is None or rc != 0:
        raise AuditReadError(f"{COULD_NOT_READ} the file list at {since[:SHORT_SHA]}")
    return list(_outside_skip_dirs(_z_entries(out)))


# [L3] Every topdown.toml path on disk, skipping skip dirs and nested repositories with their own
# Why: a nested repository (or linked worktree) holding its own topdown.toml is not judged by the
# audit (`_own_config_above`), so neither it nor anything below it is a move of this repository.
def _disk_config_paths(root: Path) -> list[str]:
    found: list[str] = []
    for current, names, files in os.walk(root):
        has_git = ".git" in names or ".git" in files
        names[:] = [name for name in names if not is_skipped_dir_name(name)]
        if has_git and Path(current) != root and CONFIG_FILENAME in files:
            names[:] = []
            continue
        if CONFIG_FILENAME in files:
            found.append((Path(current).relative_to(root) / CONFIG_FILENAME).as_posix())
    return found


# [L3] A File's UTF-8 Text On Disk: None When Absent (Or Its Folder Is A File); Raises When Unread
def read_disk_text(path: Path, label: str) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise AuditReadError(f"{COULD_NOT_READ} {label} on disk: {type(error).__name__}") from error
