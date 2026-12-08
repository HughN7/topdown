"""Deterministic, comment-preserving edits of one TOML section (pure text in, text out)."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from typing import NamedTuple

SECTION_PATTERN = re.compile(r"^\s*\[+\s*([^\[\]]+?)\s*\]+\s*(?:#.*)?$")
INVALID_TOML_MESSAGE = "Refusing to write invalid topdown.toml: {error}"
KEY_PATTERN = re.compile(r'^\s*(?:"([^"]+)"|([A-Za-z0-9_./-]+))\s*=')


class SectionEdit(NamedTuple):
    """Keys to drop from a `[section]` plus the raw lines to append to it."""

    section: str
    drop: frozenset[str]
    adds: tuple[str, ...]


# Strip `key` From [thresholds], Top Level, And Every [overrides.thresholds] Section
def strip_retired_key_text(
    toml_text: str, parsed: Mapping[str, object], *, key: str
) -> tuple[str | None, str | None]:
    current = toml_text
    table = parsed.get("thresholds")
    if isinstance(table, dict) and key in table:
        current_opt, error = rewrite_section(
            current, SectionEdit("thresholds", frozenset({key}), ())
        )
        if current_opt is None:
            return None, error
        current = current_opt
    if key in parsed:
        current = drop_top_level_text(current, key)
    if isinstance(parsed.get("overrides"), list):
        current_opt, error = drop_key_in_all_sections(current, "overrides.thresholds", key)
        if current_opt is None:
            return None, error
        current = current_opt
    return current, None


# Drop Keys (whole multi-line values) From A Section, Append Lines, Validate Result
def rewrite_section(text: str, edit: SectionEdit) -> tuple[str | None, str | None]:
    lines = text.splitlines()
    bounds = _section_bounds(lines, edit.section)
    if bounds is None and not edit.adds:
        return text, None
    if bounds is None:
        lines = [*lines, *([""] if lines else []), f"[{edit.section}]"]
        bounds = (len(lines) - 1, len(lines))
    start, end = bounds
    kept = _kept_lines(lines, start + 1, end, drop=edit.drop)
    tail = [""] if end < len(lines) else []
    out = "\n".join([*lines[: start + 1], *kept, *edit.adds, *tail, *lines[end:]]) + "\n"
    try:
        tomllib.loads(out)
    except tomllib.TOMLDecodeError as exc:
        return None, INVALID_TOML_MESSAGE.format(error=exc)
    return out, None


# Text With One Top-Level `key = value` Line Set: Replaced In Place When Present, Otherwise
# Placed After The Last Top-Level Value (Or After The Leading Comments), Before Any Table Header
def set_top_level_text(text: str, key: str, value_line: str) -> str:
    lines = text.splitlines()
    first_table = next(
        (index for index, row in enumerate(lines) if SECTION_PATTERN.match(row)), len(lines)
    )
    last_end = -1
    index = 0
    while index < first_table:
        match = KEY_PATTERN.match(lines[index])
        stop = _value_end(lines, index, first_table) if match else index
        if match and (match.group(1) or match.group(2)) == key:
            lines[index : stop + 1] = [value_line]
            return "\n".join(lines) + "\n"
        last_end = stop if match else last_end
        index = stop + 1
    if last_end >= 0:
        lines.insert(last_end + 1, value_line)
        return "\n".join(lines) + "\n"
    lead = 0
    while lead < first_table and (not lines[lead].strip() or lines[lead].lstrip().startswith("#")):
        lead += 1
    lines.insert(lead, value_line)
    if lead + 1 < len(lines) and lines[lead + 1].strip():
        lines.insert(lead + 1, "")
    return "\n".join(lines) + "\n"


# Drop `key` From Every Occurrence Of `[section]` (Such As Repeated `[overrides.thresholds]`)
def drop_key_in_all_sections(text: str, section: str, key: str) -> tuple[str | None, str | None]:
    lines = text.splitlines()
    headers = _matching_section_headers(lines)
    if not any(name == section for _, name in headers):
        return text, None
    out = list(lines[: headers[0][0]])
    for pos, (start, name) in enumerate(headers):
        end = headers[pos + 1][0] if pos + 1 < len(headers) else len(lines)
        out.append(lines[start])
        if name != section:
            out.extend(lines[start + 1 : end])
            continue
        out.extend(_kept_lines(lines, start + 1, end, drop=frozenset({key})))
        if end < len(lines):
            out.append("")
    result = ("\n".join(out) + "\n") if out else ""
    try:
        tomllib.loads(result)
    except tomllib.TOMLDecodeError as exc:
        return None, INVALID_TOML_MESSAGE.format(error=exc)
    return result, None


# Every `(header_line_index, section_name)` In Order Of Appearance
def _matching_section_headers(lines: list[str]) -> list[tuple[int, str]]:
    headers: list[tuple[int, str]] = []
    for index, row in enumerate(lines):
        match = SECTION_PATTERN.match(row)
        if match:
            headers.append((index, match.group(1)))
    return headers


# Text With One Top-Level Key Dropped (Before Any Table Header)
def drop_top_level_text(text: str, key: str) -> str:
    lines = text.splitlines()
    first_table = next(
        (index for index, row in enumerate(lines) if SECTION_PATTERN.match(row)), len(lines)
    )
    kept = _kept_lines(lines, 0, first_table, drop=frozenset({key}))
    rest = lines[first_table:]
    if kept and rest and kept[-1].strip() and rest[0].strip():
        kept.append("")
    merged = [*kept, *rest]
    return ("\n".join(merged) + "\n") if merged else ""


# Section Body Lines Without The Dropped Keys (Trailing Blank Lines Trimmed)
def _kept_lines(lines: list[str], first: int, end: int, *, drop: frozenset[str]) -> list[str]:
    kept: list[str] = []
    index = first
    while index < end:
        key_match = KEY_PATTERN.match(lines[index])
        line_key = (key_match.group(1) or key_match.group(2)) if key_match else None
        stop = _value_end(lines, index, end) if line_key in drop else None
        if stop is None:
            kept.append(lines[index])
        index = (stop or index) + 1
    while kept and not kept[-1].strip():
        kept.pop()
    return kept


# Locate [section] Body As (header_index, end_exclusive)
def _section_bounds(lines: list[str], section: str) -> tuple[int, int] | None:
    start = None
    for index, line in enumerate(lines):
        match = SECTION_PATTERN.match(line)
        if start is not None and match:
            return start, index
        if start is None and match and match.group(1) == section:
            start = index
    return None if start is None else (start, len(lines))


# Index Of The Last Line Of A (possibly multi-line) TOML Value Starting At `start`
def _value_end(lines: list[str], start: int, end: int) -> int:
    for stop in range(start, end):
        try:
            tomllib.loads("\n".join(lines[start : stop + 1]))
        except tomllib.TOMLDecodeError:
            continue
        return stop
    return end - 1
