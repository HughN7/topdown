"""Warnings about a topdown.toml: unknown keys and folders that do not exist (pure).

The functions read parsed data plus facts the shell gathered; they never touch disk. Every line is
a warning: nothing here changes an exit code or a rule.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping

from topdown.core.config import TopdownConfig
from topdown.core.config_keys import LANGUAGE_NAMES, allowed_keys

CLOSE_CUTOFF = 0.8
MAX_UNKNOWN_LINES = 6
MAX_SHOWN_CHARS = 48
GLOB_CHARS = frozenset("*?[")
UNKNOWN_LINE = "{where}: unknown key {key}{hint}; it is ignored."
MISSING_LINE = "{key} lists {entry}, which is not a folder or file under the config's folder."
CASE_LINE = "{key} lists {entry}, but the folder is spelled {actual} on disk; paths match by case."
MORE_LINE = "{count} more unknown keys not shown."
UNREADABLE_LINE = "topdown.toml cannot be used: {error}"
TOO_BIG_LINE = "topdown.toml is over {limit} bytes; config checks were skipped."
FOLDER_SETTINGS = ("boundaries.pure_dirs", "boundaries.shell_dirs", "boundaries.layers")


# [L0] One Line Per Unknown Key In A Parsed topdown.toml, Every Table (Capped)
def unknown_key_lines(raw: Mapping[str, object]) -> tuple[str, ...]:
    found = _collect_unknown(raw, allowed_keys())
    lines = [UNKNOWN_LINE.format(where=at, key=show(key), hint=hint) for at, key, hint in found]
    if len(lines) <= MAX_UNKNOWN_LINES:
        return tuple(lines)
    return (*lines[:MAX_UNKNOWN_LINES], MORE_LINE.format(count=len(lines) - MAX_UNKNOWN_LINES))


# [L1] (Table Label, Key, Did-You-Mean Hint) For Every Key No Table Accepts
def _collect_unknown(
    raw: Mapping[str, object], allowed: Mapping[str, frozenset[str]]
) -> list[tuple[str, str, str]]:
    found = _unknown_in(raw, "top level", allowed[""])
    for name in ("thresholds", "boundaries", "paths", "hook", "workspace"):
        table = raw.get(name)
        if isinstance(table, dict):
            found += _unknown_in(table, f"[{name}]", allowed[name])
    found += _language_unknown(raw.get("thresholds"), allowed["language"])
    found += _array_unknown(raw.get("overrides"), "[[overrides]]", allowed)
    boundaries = raw.get("boundaries")
    forbid = boundaries.get("forbid") if isinstance(boundaries, dict) else None
    return found + _array_unknown(forbid, "[[boundaries.forbid]]", allowed)


# [L2] Unknown Keys Inside [thresholds.<language>] Tables
def _language_unknown(thresholds: object, allowed: frozenset[str]) -> list[tuple[str, str, str]]:
    if not isinstance(thresholds, dict):
        return []
    found: list[tuple[str, str, str]] = []
    for name, value in thresholds.items():
        if isinstance(value, dict) and name in LANGUAGE_NAMES:
            found += _unknown_in(value, f"[thresholds.{name}]", allowed)
    return found


# [L2] Unknown Keys In Each Entry Of [[overrides]] (And Their thresholds) Or [[boundaries.forbid]]
def _array_unknown(
    entries: object, label: str, allowed: Mapping[str, frozenset[str]]
) -> list[tuple[str, str, str]]:
    if not isinstance(entries, list):
        return []
    is_override = label == "[[overrides]]"
    found: list[tuple[str, str, str]] = []
    for position, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            continue
        found += _unknown_in(
            entry, f"{label} entry {position}", allowed["overrides" if is_override else "forbid"]
        )
        thresholds = entry.get("thresholds")
        if is_override and isinstance(thresholds, dict):
            where = f"{label} entry {position} thresholds"
            found += _unknown_in(thresholds, where, allowed["overrides.thresholds"])
    return found


# [L3] Keys Of One Table The Allowed Set Does Not Hold, In File Order, Each With A Close Match
def _unknown_in(
    table: Mapping[str, object], where: str, allowed: frozenset[str]
) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for key in table:
        if key in allowed:
            continue
        close = difflib.get_close_matches(key, sorted(allowed), n=1, cutoff=CLOSE_CUTOFF)
        found.append((where, key, f" (did you mean {close[0]}?)" if close else ""))
    return found


# [L0] (Setting, Entry) For Each Folder A Config Names: pure_dirs, shell_dirs, layers, exclude_dirs
def folder_entries(config: TopdownConfig) -> tuple[tuple[str, str], ...]:
    boundaries = config.boundaries
    pairs = [
        *(("boundaries.pure_dirs", entry) for entry in boundaries.pure_dirs),
        *(("boundaries.shell_dirs", entry) for entry in boundaries.shell_dirs),
        *(("boundaries.layers", entry) for entry in boundaries.layers),
        *(("exclude_dirs", entry) for entry in config.exclude_dirs),
    ]
    return tuple(pair for pair in pairs if pair[1])


# [L0] One Warning Per Entry The Shell Found Wrong: problems Maps Entry To "" (Missing) Or The
# Spelling On Disk When Only The Case Differs
def folder_lines(
    entries: tuple[tuple[str, str], ...], problems: Mapping[str, str]
) -> tuple[str, ...]:
    lines: list[str] = []
    for key, entry in entries:
        if entry not in problems:
            continue
        actual = problems[entry]
        template = CASE_LINE if actual else MISSING_LINE
        lines.append(template.format(key=key, entry=show(entry), actual=show(actual)))
    return tuple(lines)


# [L3] True When A Folder Entry Is A Glob (Wildcards Are Never Reported As Missing Names)
def is_glob(entry: str) -> bool:
    return any(char in GLOB_CHARS for char in entry)


# [L3] Escape Control Characters And Non-ASCII, Cap The Length (Config Text Is Untrusted)
def show(text: object) -> str:
    escaped = str(text).encode("unicode_escape").decode("ascii")
    if len(escaped) > MAX_SHOWN_CHARS:
        return escaped[: MAX_SHOWN_CHARS - 3] + "..."
    return escaped
