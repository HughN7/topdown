"""On-disk skeleton cache for the cross-file duplicate check (`.topdown/cache/skeletons.json`).

A file's entry is keyed by its git blob sha when the bytes equal HEAD, else by their sha256, so
an edited file never matches a stale entry. A missing, corrupt or unwritable cache only means
recompute; nothing here raises.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from topdown import __version__
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules.llm08_index import SkeletonRow, skeleton_rows
from topdown.shell.git import _run_git, git_root_of
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.runner import relative_posix

CACHE_PATH = (".topdown", "cache", "skeletons.json")
# Bump whenever what or how skeletons are hashed changes (rows for an unchanged file differ
# inside one topdown version); the Lane M merge bumps it to 2 for member hashing.
CACHE_FORMAT = 1

CacheEntries = dict[str, tuple[str, tuple[SkeletonRow, ...]]]


class SkeletonIndex(NamedTuple):
    """Rows by root-relative path, with cache hits, misses and whether every file was covered."""

    rows: dict[str, tuple[SkeletonRow, ...]]
    hits: int
    misses: int
    complete: bool


# [L1] Skeleton Rows For Paths, From The Cache Where The File Key Matches; Misses Are Parsed
def skeleton_index(
    root: Path, config_root: Path, paths: Sequence[Path], *, deadline: Deadline | None
) -> SkeletonIndex:
    cached = load_cache(root)
    keys = file_keys(root, paths)
    rows: dict[str, tuple[SkeletonRow, ...]] = {}
    fresh: CacheEntries = {}
    hits = misses = 0
    complete = True
    for path in paths:
        key = keys.get(path)
        if key is None:
            continue
        rel = relative_posix(path, config_root)
        cache_rel = relative_posix(path, root)
        entry = cached.get(cache_rel)
        if entry is not None and entry[0] == key:
            rows[rel] = entry[1]
            hits += 1
            continue
        if deadline is not None and expired(deadline, monotonic()):
            complete = False
            break
        parsed_rows = _parse_rows(path, rel)
        if parsed_rows is None:
            continue
        rows[rel] = parsed_rows
        fresh[cache_rel] = (key, parsed_rows)
        misses += 1
    save_cache(root, {**cached, **fresh})
    return SkeletonIndex(rows, hits, misses, complete)


# [L2] Cache Key Per Path: Blob Sha For Files Equal To HEAD, Content Sha256 For Any Other
def file_keys(root: Path, paths: Sequence[Path]) -> dict[Path, str]:
    git_root = git_root_of(root)
    blobs = _head_blobs(git_root) if git_root is not None else {}
    keys: dict[Path, str] = {}
    for path in paths:
        try:
            data = path.read_bytes()
        except OSError:
            continue
        keys[path] = _one_key(data, _head_sha(path, git_root, blobs))
    return keys


# [L3] The Blob Key When The Bytes Equal HEAD's, Else The Content-Hash Key
def _one_key(data: bytes, head_sha: str | None) -> str:
    if head_sha is not None:
        blob = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False)
        if blob.hexdigest() == head_sha:
            return f"blob:{head_sha}"
    return "sha256:" + hashlib.sha256(data).hexdigest()


# [L3] The HEAD Blob Sha Recorded For A Path (None When Untracked Or Outside Git)
def _head_sha(path: Path, git_root: Path | None, blobs: Mapping[str, str]) -> str | None:
    if git_root is None:
        return None
    try:
        return blobs.get(path.resolve().relative_to(git_root).as_posix())
    except ValueError:
        return None


# [L3] `{path relative to the git root: blob sha}` At HEAD ({} Outside Git Or On Any Failure)
def _head_blobs(git_root: Path) -> dict[str, str]:
    out, rc = _run_git(git_root, ("ls-tree", "-r", "-z", "HEAD"))
    if out is None or rc != 0:
        return {}
    blobs: dict[str, str] = {}
    for record in out.decode("utf-8", errors="replace").split("\0"):
        meta, _, name = record.partition("\t")
        parts = meta.split()
        if name and len(parts) == 3 and parts[1] == "blob":
            blobs[name] = parts[2]
    return blobs


# [L2] Cached Entries ({} On A Missing, Unreadable, Mismatched Or Malformed File; Never Raises)
def load_cache(root: Path) -> CacheEntries:
    try:
        data = json.loads(root.joinpath(*CACHE_PATH).read_text(encoding="utf-8"))
        if data["format"] != CACHE_FORMAT or data["version"] != __version__:
            return {}
        entries = {rel: _decode_entry(item) for rel, item in data["files"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    if any(entry is None for entry in entries.values()):
        return {}
    return {rel: entry for rel, entry in entries.items() if entry is not None}


# [L3] One Cached File Entry (None When Its Shape Is Wrong)
def _decode_entry(item: object) -> tuple[str, tuple[SkeletonRow, ...]] | None:
    if not isinstance(item, dict) or not isinstance(item.get("key"), str):
        return None
    raw = item.get("rows")
    if not isinstance(raw, list):
        return None
    rows: list[SkeletonRow] = []
    for row in raw:
        if not (isinstance(row, list) and len(row) == 3):
            return None
        digest, line, name = row
        if not (isinstance(digest, str) and isinstance(line, int) and isinstance(name, str)):
            return None
        rows.append(SkeletonRow(digest, line, name))
    return item["key"], tuple(rows)


# [L2] Write The Cache Atomically; The Failure Reason Or None (Never Raises)
def save_cache(
    root: Path, entries: Mapping[str, tuple[str, tuple[SkeletonRow, ...]]]
) -> str | None:
    target = root.joinpath(*CACHE_PATH)
    scratch = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    files = {}
    for rel, (key, rows) in entries.items():
        files[rel] = {"key": key, "rows": [list(row) for row in rows]}
    body = {"format": CACHE_FORMAT, "version": __version__, "files": files}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _ensure_ignore(target.parent.parent)
        scratch.write_text(json.dumps(body), encoding="utf-8")
        os.replace(scratch, target)
    except OSError as err:
        scratch.unlink(missing_ok=True)
        return f"skeleton cache not saved: {err}"
    return None


# [L3] `.topdown/.gitignore` With `*` So The Cache Never Shows In Git (Existing File Kept)
def _ensure_ignore(topdown_dir: Path) -> None:
    ignore = topdown_dir / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")


# [L3] Rows Of One File, Parsed Fresh (None When It Cannot Be Read)
def _parse_rows(path: Path, rel: str) -> tuple[SkeletonRow, ...] | None:
    try:
        source = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None
    parsed = build_parsed_file(source, rel, str(path), probe_grammar_facts())
    return skeleton_rows(parsed)
