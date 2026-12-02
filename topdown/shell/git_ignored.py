"""Untracked git-ignored source files, for the Stop notice that says they were not checked."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from time import monotonic

from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.git_deadline import git_call_seconds

IGNORED_LISTING_SECONDS = 2.0  # Why: a notice must never cost the hook its time
IGNORED_LS_ARGS = (
    "ls-files",
    "--others",
    "--ignored",
    "--exclude-standard",
    "--directory",
    "--full-name",
    "-z",
)


# [L1] Untracked Git-Ignored Source Files (Supported, Outside Skip Dirs), Sorted, At Most LIMIT.
# One `ls-files --directory` call collapses ignored directories (so `node_modules` is never walked);
# a collapsed directory that is not a skip dir is walked within the time limit. Any failure: ().
def ignored_source_files(root: Path, limit: int) -> tuple[str, ...]:
    allowed = min(IGNORED_LISTING_SECONDS, git_call_seconds())
    if allowed <= 0:
        return ()
    deadline = monotonic() + allowed
    try:
        proc = subprocess.run(
            ["git", *IGNORED_LS_ARGS],
            cwd=str(root),
            capture_output=True,
            timeout=allowed,
            check=False,
        )
        if proc.returncode != 0:
            return ()
        found: set[str] = set()
        for entry in proc.stdout.decode("utf-8", errors="replace").split("\0"):
            found.update(_ignored_sources(root, entry, deadline))
    except (OSError, subprocess.SubprocessError):
        return ()
    return tuple(sorted(found)[:limit])


# [L2] The Source Files One Ignored Listing Entry Stands For (A Collapsed Directory Is Walked)
def _ignored_sources(root: Path, entry: str, deadline: float) -> Iterator[str]:
    if not entry.endswith("/"):
        if _is_ignored_source(entry):
            yield entry
        return
    if any(is_skipped_dir_name(part) for part in PurePosixPath(entry).parts):
        return
    for dir_path, dir_names, file_names in os.walk(root / entry):
        if monotonic() > deadline:
            return
        dir_names[:] = [name for name in dir_names if not is_skipped_dir_name(name)]
        base = Path(dir_path).relative_to(root).as_posix()
        yield from (f"{base}/{name}" for name in file_names if _is_ignored_source(f"{base}/{name}"))


# [L3] A Supported Source Path Whose Directories Hold No Skip Directory
def _is_ignored_source(rel: str) -> bool:
    directories = PurePosixPath(rel).parts[:-1]
    if any(is_skipped_dir_name(part) for part in directories):
        return False
    return spec_for_path(rel) is not None or is_svelte_path(rel)
