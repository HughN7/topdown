"""Matching a path against a folder, file or glob the project wrote for CANON-02/layer-import."""

from __future__ import annotations

from topdown.core.testing_scope import glob_match

GLOB_CHARS = frozenset("*?[")


# [L3] A Path Is, Or Lies Under, A Written Entry (A Glob, A File, Or A Folder Name)
def entry_covers(entry: str, path: str) -> bool:
    folder = entry.rstrip("/")
    if not folder:
        return False
    if GLOB_CHARS & set(folder):
        return glob_match(folder, path)
    return path == folder or path.startswith(f"{folder}/")
