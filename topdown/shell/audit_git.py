"""Read-only git readers for `topdown audit` (lane A2): file set, reflogs, blobs at since."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from topdown.core.audit.models import RefMove


class ResolvedSince(NamedTuple):
    """`commit` is the full hash, or None with `error` explaining why (unknown, shallow, empty)."""

    commit: str | None
    error: str | None


class AuditFileSet(NamedTuple):
    """Repo-relative paths: changed since, untracked, ignored, nested-repo files, and read errors."""

    changed: tuple[str, ...]
    untracked: tuple[str, ...]
    ignored: tuple[str, ...]
    nested: tuple[str, ...]
    unreadable: tuple[str, ...]


# [L0] Resolve `--since` To A Commit Hash Or An Error Message (Unknown, Shallow, No Commits)
def resolve_since(root: Path, since: str) -> ResolvedSince:
    raise NotImplementedError


# [L0] Changed + Untracked + Ignored Files And Files Inside Nested Repos Under Root
def audit_file_set(root: Path, since: str) -> AuditFileSet:
    raise NotImplementedError


# [L0] Text Of `rel` At The Since Commit, None When Absent There
def since_blob(root: Path, since: str, rel: str) -> str | None:
    raise NotImplementedError


# [L0] Reflog Entries Of `refs/remotes/*` Newer Than Since (Fetch Entries Included, Unclassified)
def remote_ref_moves(root: Path, since: str) -> list[RefMove]:
    raise NotImplementedError


# [L0] Reflog Entries Of `refs/topdown/trust/*` Newer Than Since
def trust_ref_moves(root: Path, since: str) -> list[RefMove]:
    raise NotImplementedError
