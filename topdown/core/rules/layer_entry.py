"""Matching a path against a folder, file or glob the project wrote for CANON-02/layer-import."""

from __future__ import annotations

from topdown.core.testing_scope import glob_match

GLOB_CHARS = frozenset("*?[")


# [L3] A Path Is, Or Lies Under, A Written Entry (A Folder Or File Literally, Or A Glob)
def entry_covers(entry: str, path: str) -> bool:
    folder = entry.replace("\\", "/").rstrip("/")
    target = path.replace("\\", "/")
    if not folder:
        return False
    if target == folder or target.startswith(f"{folder}/"):
        return True
    return bool(GLOB_CHARS & set(folder)) and glob_match(folder, target)
