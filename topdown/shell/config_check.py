"""Config warnings for one topdown.toml: unknown keys, missing folders, an unusable file (shell).

Only the governing file is read (the one given); no repository walk. Every line is a warning.
"""

from __future__ import annotations

import fnmatch
import os
import tomllib
from collections.abc import Mapping
from pathlib import Path

from topdown.core.config import load_config_from_toml
from topdown.core.config_checks import (
    TOO_BIG_LINE,
    UNREADABLE_LINE,
    folder_entries,
    folder_lines,
    is_glob,
    show,
    unknown_key_lines,
)

MAX_CONFIG_BYTES = 1_000_000
MAX_FOLDER_ENTRIES = 200


# [L0] Warning Lines For One topdown.toml File (Empty When It Is Clean Or Absent)
def config_check_lines(config_path: Path | None) -> tuple[str, ...]:
    if config_path is None or not config_path.is_file():
        return ()
    try:
        if config_path.stat().st_size > MAX_CONFIG_BYTES:
            return (TOO_BIG_LINE.format(limit=MAX_CONFIG_BYTES),)
        text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return (UNREADABLE_LINE.format(error=show(exc)),)
    try:
        raw = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as exc:
        return (UNREADABLE_LINE.format(error=show(exc)),)
    lines = list(unknown_key_lines(raw))
    config, error = load_config_from_toml(text, config_path.parent.as_posix())
    if error is not None:
        return (*lines, UNREADABLE_LINE.format(error=show(error)))
    entries = folder_entries(config)[:MAX_FOLDER_ENTRIES]
    problems = folder_problems(config_path.parent, [entry for _key, entry in entries])
    return (*lines, *folder_lines(entries, problems))


# [L1] Entry -> "" When Nothing Matches Under The Folder; Entry -> Disk Spelling On A Case Mismatch
def folder_problems(root: Path, entries: list[str]) -> Mapping[str, str]:
    problems: dict[str, str] = {}
    for entry in dict.fromkeys(entries):
        found = _lookup(root, entry)
        if found is not None:
            problems[entry] = found
    return problems


# [L2] None When The Entry Exists As Written; "" When Absent; The Disk Spelling On A Case Mismatch
def _lookup(root: Path, entry: str) -> str | None:
    current = root
    walked: list[str] = []
    for segment in entry.split("/"):
        if segment in ("", "."):
            continue
        names = _names(current)
        if names is None:
            return None  # cannot be listed: not judged, so no warning
        if segment in names:
            current, walked = current / segment, [*walked, segment]
            continue
        return _absent(segment, names, walked)
    return None


# [L3] A Segment Missing From A Listed Folder: Absent (""), Spelled Differently, Or Not Judged
def _absent(segment: str, names: frozenset[str], walked: list[str]) -> str | None:
    if segment == "..":
        return None  # leaves the folder: not judged
    if is_glob(segment):
        matched = segment == "**" or any(fnmatch.fnmatchcase(name, segment) for name in names)
        return None if matched else ""
    exact = next((name for name in names if name.lower() == segment.lower()), None)
    return "" if exact is None else "/".join([*walked, exact])


# [L3] Names Directly Inside A Folder, Or None When It Cannot Be Listed (Loops, Permissions)
def _names(folder: Path) -> frozenset[str] | None:
    try:
        with os.scandir(folder) as listing:
            return frozenset(entry.name for entry in listing)
    except (OSError, ValueError):
        return None
