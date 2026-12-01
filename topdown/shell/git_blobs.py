"""One `git cat-file --batch` read of the base-ref blobs for every changed file (Stop speed)."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from topdown.shell.git_deadline import git_call_seconds, note_git_stall

_BLOBS: ContextVar[dict[tuple[Path, str, str], str] | None] = ContextVar(
    "git_blob_prefetch", default=None
)


# [L0] The Prefetched Text Of `rel` At `ref` (None When Not Prefetched Or Absent At The Ref)
def cached_blob(git_root: Path, ref: str, rel_posix: str) -> str | None:
    memo = _BLOBS.get()
    return None if memo is None else memo.get((git_root, ref, rel_posix))


# [L0] Within The Block, Base Blobs Of The Paths Come From One Batched Git Call
@contextmanager
def prefetched_blobs(git_root: Path, ref: str | None, rel_paths: Sequence[str]) -> Iterator[None]:
    found = _batch_read(git_root, ref, rel_paths) if ref is not None and rel_paths else {}
    token = _BLOBS.set({(git_root, ref or "", rel): text for rel, text in found.items()})
    try:
        yield
    finally:
        _BLOBS.reset(token)


# [L1] `{path: text at ref}` For Every Path Present At The Ref ({} On Any Git Failure)
def _batch_read(git_root: Path, ref: str, rel_paths: Sequence[str]) -> dict[str, str]:
    rel_paths = [rel for rel in rel_paths if "\n" not in rel and "\r" not in rel]
    request = "".join(f"{ref}:{rel}\n" for rel in rel_paths).encode("utf-8")
    allowed = git_call_seconds()
    if allowed <= 0:
        note_git_stall(allowed)
        return {}
    try:
        proc = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=str(git_root),
            input=request,
            capture_output=True,
            timeout=allowed,
            check=False,
        )
    except subprocess.TimeoutExpired:
        note_git_stall(allowed)
        return {}
    except (OSError, subprocess.SubprocessError):
        return {}
    return _parse_batch(proc.stdout, ref, rel_paths) if proc.returncode == 0 else {}


# [L2] The Batch Reply Read In Request Order; Only `blob` Replies Are Kept, Any Odd Header Aborts
def _parse_batch(data: bytes, ref: str, rel_paths: Sequence[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    position = 0
    for rel in rel_paths:
        end = data.find(b"\n", position)
        if end < 0:
            return {}
        line = data[position:end]
        position = end + 1
        if line == f"{ref}:{rel} missing".encode("utf-8"):
            continue  # a path may hold spaces, so a "missing" reply is matched whole, not split
        fields = line.split()
        if len(fields) != 3 or not fields[2].isdigit():
            return {}  # out of step: never guess which path a later reply belongs to
        size = int(fields[2])
        if fields[1] == b"blob":
            found[rel] = data[position : position + size].decode("utf-8", errors="replace")
        position += size + 1
    return found
