"""Read-only git readers for `topdown audit` (lane A2): file set, reflogs, blobs at since.

Every reader asks git through `_run_git` and never writes refs, files or caches. `root` is the
repository top (what `git_root_of` returns): git lists are taken from there. Reflogs are read from
git's own log files, because `git log -g` silently skips a ref whose target is a blob (a trust
backup is one), so it cannot see those moves at all.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from topdown.core.audit.models import COULD_NOT_READ, RefMove
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.git import _run_git, _z_entries, git_root_of, resolve_commit
from topdown.shell.git_deadline import clear_git_stall, git_stall_text, git_stalled
from topdown.shell.git_refs import is_option_like
from topdown.shell.trust_ref import TRUST_REFS, is_shallow

NO_COMMITS_ERROR = "nothing to audit: repository has no commits"
NOT_A_REPO_ERROR = "not inside a git repository"
SHALLOW_HINT = "this is a shallow clone, so the commit may be cut off; run `git fetch --unshallow`"
_REMOTE_REFS = "refs/remotes"
UNKNOWN_COMMIT = "unknown commit '{since}'"
UNREADABLE_DIR = "could not read {name}: {why}"
_ZERO_DIGIT = "0"
_SHORT_SHA = 7


class ResolvedSince(NamedTuple):
    """`commit` is the full hash, or None with `error` explaining why (unknown, shallow, empty)."""

    commit: str | None
    error: str | None


class AuditFileSet(NamedTuple):
    """Repo-relative paths: changed, untracked, ignored, nested-repo files, unreadable ones."""

    changed: tuple[str, ...]
    untracked: tuple[str, ...]
    ignored: tuple[str, ...]
    nested: tuple[str, ...]
    unreadable: tuple[str, ...]


class ReflogLine(NamedTuple):
    """One parsed reflog line: the old and new object ids, the unix time, and the message."""

    old: str
    new: str
    stamp: int
    message: str


class AuditReadError(RuntimeError):
    """git could not give the reflog or commit data an audit needs. The audit must say so, not
    print a clean result."""


# [L0] Resolve `--since` To A Commit Hash Or An Error Message (Unknown, Shallow, No Commits)
def resolve_since(root: Path, since: str) -> ResolvedSince:
    if is_option_like(since):
        return ResolvedSince(None, f"'{since}' reads as a command-line option, not a commit")
    clear_git_stall()
    if git_root_of(root) is None:
        stalled = git_stalled()
        return ResolvedSince(None, git_stall_text() if stalled else NOT_A_REPO_ERROR)
    commit = resolve_commit(root, since)
    if commit is not None:
        return ResolvedSince(commit, None)
    if resolve_commit(root, "HEAD") is None:
        return ResolvedSince(None, NO_COMMITS_ERROR)
    return ResolvedSince(None, _unknown_commit_error(root, since))


# [L1] The "Unknown Commit" Message, With A Shallow-Clone Hint When The Commit May Be Cut Off
def _unknown_commit_error(root: Path, since: str) -> str:
    message = UNKNOWN_COMMIT.format(since=since)
    if is_shallow(root):
        return f"{message}: {SHALLOW_HINT}"
    return message


# [L0] Changed + Untracked + Ignored Files And Files Inside Nested Repos Under Root
def audit_file_set(root: Path, since: str) -> AuditFileSet:
    if is_option_like(since):
        return AuditFileSet((), (), (), (), (f"--since '{since}' is not a commit",))
    changed, changed_error = _listing(
        root, "changed files", ("diff", "--name-only", "--diff-filter=d", "-z", since, "--")
    )
    untracked, untracked_error = _listing(
        root, "untracked files", ("ls-files", "--others", "--exclude-standard", "--full-name", "-z")
    )
    ignored, ignored_error = _listing(
        root,
        "ignored files",
        ("ls-files", "--others", "--ignored", "--exclude-standard", "--full-name", "-z"),
    )
    nested, walk_failures = _nested_files(root)
    errors = tuple(error for error in (changed_error, untracked_error, ignored_error) if error)
    return AuditFileSet(
        changed=_file_entries(changed),
        untracked=_file_entries(untracked),
        ignored=_outside_skip_dirs(_file_entries(ignored)),
        nested=nested,
        unreadable=(*errors, *walk_failures),
    )


# [L2] Paths From One NUL-Separated Git Listing, Or The Reason Git Could Not List Them
def _listing(
    root: Path, label: str, git_args: tuple[str, ...]
) -> tuple[tuple[str, ...], str | None]:
    out, rc = _run_git(root, git_args)
    if out is None:
        return (), f"{label} failed: git could not run"
    if rc != 0:
        return (), f"{label} failed: git exited with code {rc}"
    return _z_entries(out), None


# [L3] Listed Entries That Are Files: A Trailing Slash Marks A Directory (A Nested Repo), Dropped
def _file_entries(paths: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(path for path in paths if not path.endswith("/"))


# [L3] The Paths Whose Directories Hold No Topdown Skip Directory (`node_modules`, `.venv`...)
def _outside_skip_dirs(paths: tuple[str, ...]) -> tuple[str, ...]:
    kept: list[str] = []
    for path in paths:
        directories = PurePosixPath(path).parts[:-1]
        if not any(is_skipped_dir_name(part) for part in directories):
            kept.append(path)
    return tuple(kept)


# [L1] Files Under Every Nested Git Repository Below Root, Plus Any Directory Git Could Not Walk
def _nested_files(root: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    base = root.resolve()
    failures: list[OSError] = []
    found: list[str] = []
    for repo_dir in _nested_repo_dirs(base, failures):
        found.extend(_files_under(repo_dir, base, failures))
    reasons = tuple(
        UNREADABLE_DIR.format(name=error.filename or "a directory", why=error.strerror or error)
        for error in failures
    )
    return tuple(sorted(found)), reasons


# [L2] Directories Below Base That Hold Their Own `.git`: Outermost Only, Skip Directories Pruned
def _nested_repo_dirs(base: Path, failures: list[OSError]) -> list[Path]:
    repos: list[Path] = []
    for dirpath, dirnames, _filenames in _walk(base, failures):
        kept, found = _sort_child_dirs(Path(dirpath), dirnames)
        repos.extend(found)
        dirnames[:] = kept
    return repos


# [L3] Split Child Directory Names Into (Keep Walking, Nested Repo Dirs); Skip Directories Dropped
def _sort_child_dirs(parent: Path, names: list[str]) -> tuple[list[str], list[Path]]:
    kept: list[str] = []
    found: list[Path] = []
    for name in names:
        if is_skipped_dir_name(name):
            continue
        if (parent / name / ".git").exists():
            found.append(parent / name)
        else:
            kept.append(name)
    return kept, found


# [L2] Repo-Relative POSIX Paths Of Every File Under One Directory (Skip Directories Pruned)
def _files_under(directory: Path, base: Path, failures: list[OSError]) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in _walk(directory, failures):
        dirnames[:] = [name for name in dirnames if not is_skipped_dir_name(name)]
        for name in filenames:
            found.append((Path(dirpath) / name).relative_to(base).as_posix())
    return found


# [L3] `os.walk` Whose Unreadable Directories Are Collected In `failures`, Not Skipped Silently
def _walk(directory: Path, failures: list[OSError]) -> Iterator[tuple[str, list[str], list[str]]]:
    return os.walk(directory, onerror=failures.append)


# [L0] Text Of `rel` At The Since Commit: None When Absent There; Raises When Git Cannot Give It
def read_at_since(root: Path, since: str, rel: str) -> str | None:
    raw = _blob_bytes(root, since, rel)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _unread_at(rel, since) from error


# [L0] Text Of `rel` At Since For `audit_cmd`: Absent Or Unread Both Read As None (Lenient)
# Why: the audit's moves read through `read_at_since`, which names an unread file. This lenient
# reader still backs the judged-file and approved-config reads in `audit_cmd`, outside this lane.
def since_blob(root: Path, since: str, rel: str) -> str | None:
    try:
        raw = _blob_bytes(root, since, rel)
    except AuditReadError:
        return None
    return None if raw is None else raw.decode("utf-8", errors="replace")


# [L2] The Bytes `git show` gives for `rel` at `since`: None Only When git lists no such path there
def _blob_bytes(root: Path, since: str, rel: str) -> bytes | None:
    if is_option_like(since):
        raise _unread_at(rel, since)
    out, rc = _run_git(root, ("show", f"{since}:{rel}"))
    if out is not None and rc == 0:
        return out
    # Why: a failed `show` is absent only when `ls-tree` says the path is not in that tree.
    listed, list_rc = _run_git(
        root, ("ls-tree", "-z", "--full-tree", "--name-only", since, "--", rel)
    )
    if listed is not None and list_rc == 0 and rel not in _z_entries(listed):
        return None
    raise _unread_at(rel, since)


# [L3] The Error For A Path git could not give at a commit (named, so it never reads as absent)
def _unread_at(rel: str, since: str) -> AuditReadError:
    return AuditReadError(f"{COULD_NOT_READ} {rel} at {since[:_SHORT_SHA]}")


# [L0] Reflog Entries Of `refs/remotes/*` Newer Than Since (Fetch Entries Included, Unclassified)
def remote_ref_moves(root: Path, since: str) -> list[RefMove]:
    return _moves_under(root, since, _REMOTE_REFS)


# [L0] Reflog Entries Of `refs/topdown/trust/*` Newer Than Since
# Limits: git writes a reflog for a ref only if `core.logAllRefUpdates` allows it. The default
# (`true` in a non-bare repo) logs branches, remote-tracking refs, notes and HEAD, not
# `refs/topdown/`, so with the default config this returns nothing even after a trust backup moved.
# A ref with no reflog gives no entry: there is no reliable "before" value to compare with, and the
# audit never writes config to switch logging on (the trust-file diff is the other check). Deleting
# a ref also deletes its reflog, so a deleted trust ref is not reported here.
def trust_ref_moves(root: Path, since: str) -> list[RefMove]:
    return _moves_under(root, since, TRUST_REFS)


# [L0] `refs/remotes/*` Refs That Exist But Have No Reflog File, So No Move Of Them Can Be Read
def remote_refs_without_reflog(root: Path) -> list[str]:
    return _refs_without_reflog(root, _REMOTE_REFS)


# [L0] `refs/topdown/trust/*` Refs With No Reflog File (Git Does Not Log This Namespace)
def trust_refs_without_reflog(root: Path) -> list[str]:
    return _refs_without_reflog(root, TRUST_REFS)


# [L1] Full Names Of Refs Under A Prefix Whose Reflog File Is Missing (Same Git Calls As Moves)
def _refs_without_reflog(root: Path, prefix: str) -> list[str]:
    refs = _refs_under(root, prefix)
    if not refs:
        return []
    _require_files_backend(root)
    return [ref for ref in refs if not _reflog_path(root, ref).is_file()]


# [L1] Every Reflog Move Under A Ref Prefix Whose Entry Is Not Older Than Since's Commit Time
def _moves_under(root: Path, since: str, prefix: str) -> list[RefMove]:
    if is_option_like(since):
        raise AuditReadError(f"'{since}' is not a commit reference")
    refs = _refs_under(root, prefix)
    if not refs:
        return []
    _require_files_backend(root)
    since_time = _committer_time(root, since)
    moves: list[RefMove] = []
    for ref in refs:
        moves.extend(_reflog_moves(root, ref, since_time))
    return moves


# [L3] Committer Time (Unix Seconds) Of A Commit; Any Failure Raises AuditReadError
def _committer_time(root: Path, since: str) -> int:
    out, rc = _run_git(root, ("show", "-s", "--format=%ct", since, "--"))
    text = out.decode("utf-8", errors="replace").strip() if out is not None and rc == 0 else ""
    if not text.isdigit():
        raise AuditReadError(f"could not read the commit time of '{since}'")
    return int(text)


# [L3] Full Names Of Every Ref Under A Prefix; A Git Failure Raises AuditReadError
def _refs_under(root: Path, prefix: str) -> list[str]:
    out, rc = _run_git(root, ("for-each-ref", "--format=%(refname)", prefix))
    if out is None or rc != 0:
        raise AuditReadError(f"could not list the refs under {prefix}")
    return out.decode("utf-8", errors="replace").split()


# [L3] Reflog Files Exist Only For The `files` Ref Backend; Any Other Format Raises, Never Clean
def _require_files_backend(root: Path) -> None:
    out, rc = _run_git(root, ("rev-parse", "--show-ref-format"))
    if out is None or rc != 0 or out.strip() != b"files":
        raise AuditReadError("reflogs are read only for git's files ref storage, not reftable")


# [L2] The Moves One Ref's Reflog Records At Or After `since_time`, Oldest First
def _reflog_moves(root: Path, ref: str, since_time: int) -> list[RefMove]:
    moves: list[RefMove] = []
    for line in _read_reflog_lines(_reflog_path(root, ref), ref):
        entry = _parse_reflog_line(line, ref)
        if entry.stamp >= since_time:
            old, new = _unset_oid(entry.old), _unset_oid(entry.new)
            moves.append(RefMove(ref=ref, old=old, new=new, reason=entry.message))
    return moves


# [L3] Where Git Keeps A Ref's Reflog File (`git rev-parse --git-path`; Relative To The Top)
def _reflog_path(root: Path, ref: str) -> Path:
    out, rc = _run_git(root, ("rev-parse", "--git-path", f"logs/{ref}"))
    if out is None or rc != 0:
        raise AuditReadError(f"could not locate the reflog of {ref}")
    return root / out.decode("utf-8", errors="replace").strip()


# [L3] Lines Of A Reflog File, Oldest First; A Missing File Means The Ref Has No Reflog
def _read_reflog_lines(path: Path, ref: str) -> list[str]:
    if not path.is_file():
        return []
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError as error:
        raise AuditReadError(f"could not read the reflog of {ref}: {error.strerror}") from error
    return [line for line in text.split("\n") if line]


# [L3] One Reflog Line `old new who <unix> tz<TAB>message`; A Malformed Line Raises
def _parse_reflog_line(line: str, ref: str) -> ReflogLine:
    head, _tab, message = line.partition("\t")
    fields = head.split(" ")
    if len(fields) < 5 or not fields[-2].isdigit():
        raise AuditReadError(f"unreadable reflog entry for {ref}")
    return ReflogLine(fields[0], fields[1], int(fields[-2]), message)


# [L3] An All-Zero Object Id (Ref Created Or Deleted) As "", Else The Id Unchanged
def _unset_oid(oid: str) -> str:
    return "" if not oid.strip(_ZERO_DIGIT) else oid
