"""Which declared boundary directory an import reaches, read from paths alone (pure)."""

from __future__ import annotations

import posixpath
import re
from typing import Literal

from topdown.core.graph.import_resolvers import py_candidates, ts_candidates
from topdown.core.rules.layer_entry import entry_covers

ImportVerdict = Literal["inside", "outside", "unchecked"]

SEGMENT_SPLIT = re.compile(r"[/.:\\]+")
IGNORED_SEGMENTS = frozenset({"crate", "self", "super"})
SOURCE_ROOTS = frozenset({"src", "lib", "app"})
PYTHON_ROOTS = ("", *sorted(SOURCE_ROOTS))
TS_LANGUAGES = frozenset({"typescript", "tsx", "javascript", "jsx", "svelte"})
TS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".svelte")
ALIAS_PREFIXES = ("@/", "~/", "#", "$lib/")
RELATIVE_PREFIXES = ("./", "../")
EXACT_RANK = 10**6
WILDCARDS = frozenset("*?")


# [L1] Whether An Import Lands Inside, Outside Or Cannot Be Told Against Declared Entries
def classify_import(
    language: str,
    importer: str,
    target: str,
    dirs: tuple[str, ...],
    *,
    rivals: tuple[str, ...] = (),
) -> ImportVerdict:
    importer_path = importer.replace("\\", "/")
    raw = target.replace("\\", "/")
    entries = tuple(entry.replace("\\", "/") for entry in dirs)
    if raw.startswith("node:"):
        return "outside"
    family = _family(language, importer_path)
    if family == "tail" or raw.startswith(ALIAS_PREFIXES):
        return "inside" if _tail_match(target.lstrip("#"), entries) else "outside"
    candidates = lexical_candidates(language, importer_path, target)
    # With overlapping entries the most specific one owns a path; a tie goes to `dirs`.
    if any(owned_by(path, entries, rivals) for path in candidates):
        return "inside"
    # Python packages sit under roots a path cannot name, so a segment tail still counts there.
    # A relative import (leading dots) is exact and gets no tail fallback.
    if family == "python" and not raw.startswith(".") and _tail_match(target, entries):
        return "inside"
    if family == "ts" and raw.startswith("/"):
        return "unchecked"
    if family == "ts" and not raw.startswith(".") and _tail_match(raw, entries):
        return "unchecked"
    return "outside"


# [L2] Whether The Most Specific Covering Entry Of A Path Is In `mine` (A Tie Goes To `mine`)
def owned_by(path: str, mine: tuple[str, ...], other: tuple[str, ...]) -> bool:
    mine_rank = _specificity(path, mine)
    return mine_rank >= 0 and mine_rank >= _specificity(path, other)


# [L2] Candidate Repo-Relative Paths An Import Could Mean (Empty: Not Resolvable By Text)
def lexical_candidates(language: str, importer: str, target: str) -> tuple[str, ...]:
    importer_path = importer.replace("\\", "/")
    family = _family(language, importer_path)
    if family == "python":
        return _python_paths(importer_path, target)
    if family == "ts":
        return _ts_relative(importer_path, target.replace("\\", "/"))
    return ()


# [L2] The Old Segment-Window Matcher Applied To Declared Directory Entries
def _tail_match(target: str, dirs: tuple[str, ...]) -> bool:
    needles = []
    for entry in dirs:
        parts = tuple(part for part in entry.replace("\\", "/").split("/") if part)
        if parts:
            needles.append(parts)
    return matches_shell_import(target, tuple(needles))


# [L3] Import Whose Path Segments Contain A Shell Directory (Or Its Source-Root-Less Tail)
def matches_shell_import(target: str, shell_segments: tuple[tuple[str, ...], ...]) -> bool:
    segments = tuple(
        seg for seg in SEGMENT_SPLIT.split(target) if seg and seg not in IGNORED_SEGMENTS
    )
    needles = [needle for needle in shell_segments if needle]
    needles += [
        needle[1:] for needle in shell_segments if len(needle) > 1 and needle[0] in SOURCE_ROOTS
    ]
    windows: set[tuple[str, ...]] = set()
    for needle in needles:
        for idx in range(len(segments) - len(needle) + 1):
            windows.add(segments[idx : idx + len(needle)])
    return bool(segments) and any(needle in windows for needle in needles)


# [L3] Literal Folder Depth Of The Best Entry Covering A Path (Exact File Wins); -1 If None
def _specificity(path: str, entries: tuple[str, ...]) -> int:
    best = -1
    target = path.replace("\\", "/")
    for entry in entries:
        if not entry_covers(entry, path):
            continue
        folder = entry.replace("\\", "/").rstrip("/")
        segments = folder.split("/")
        wild = [idx for idx, segment in enumerate(segments) if WILDCARDS & set(segment)]
        depth = wild[0] if wild else len(segments)
        exact = not wild and target == folder
        best = max(best, EXACT_RANK if exact else depth)
    return best


# [L3] Which Resolver Family Reads This Importer's Imports
def _family(language: str, importer: str) -> str:
    if language == "python" or (not language and importer.endswith(".py")):
        return "python"
    if language in TS_LANGUAGES or importer.lower().endswith(TS_SUFFIXES):
        return "ts"
    return "tail"


# [L3] Repo-Relative Candidate Paths For A TypeScript Relative Import
def _ts_relative(importer: str, target: str) -> tuple[str, ...]:
    if target.startswith("/"):
        base = posixpath.normpath(target.lstrip("/") or ".")
    elif target.startswith(RELATIVE_PREFIXES) or target in {".", ".."}:
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), target))
    else:
        return ()
    if base == ".." or base.startswith(("../", "/")):
        return ()
    return tuple(ts_candidates("" if base == "." else base))


# [L3] Repo-Relative Candidate Paths For A Python Dotted Or Relative Import
def _python_paths(importer: str, target: str) -> tuple[str, ...]:
    stripped = target.lstrip(".")
    dot_count = len(target) - len(stripped)
    parts = [part for part in stripped.split(".") if part]
    if not parts:
        return ()
    roots = PYTHON_ROOTS
    if dot_count > 0:
        roots = (posixpath.dirname(importer),)
        for _ in range(dot_count - 1):
            roots = (posixpath.dirname(roots[0]),)
    found: list[str] = []
    for root in roots:
        found.extend(py_candidates(posixpath.join(root, *parts)))
    return tuple(found)
