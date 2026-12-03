"""Guarded [thresholds] flag writes: one edit, original line endings, refused when unsafe."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from topdown.core.config_guard import (
    Expectation,
    guard_reason,
    refusal_line,
    restore_line_endings,
    split_line_endings,
)
from topdown.shell.config_write import unwritable_reason, write_atomically

THRESHOLDS_HEADER = re.compile(r"^\s*\[thresholds\]\s*(#.*)?$")
TABLE_HEADER = re.compile(r"^\s*\[")
# Characters str.splitlines() also ends a line on; set_threshold_text would turn them into LF
OTHER_LINE_BREAKS = ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " ")


# [L0] Write One Boolean [thresholds] Key Into topdown.toml (Created If Missing); The Status Word,
# Or "not changed" With The Reason When The File Is Left Alone (Unreadable, Unsafe, Read-Only,
# Failed Write)
def apply_threshold_file(toml_path: Path, key: str, *, enabled: bool, dry_run: bool) -> str:
    existed = toml_path.is_file()
    raw, read_error = read_threshold_text(toml_path)
    if read_error is not None:
        return f"not changed: {read_error}"
    final, refusal = plan_threshold_edit(raw, key, enabled=enabled)
    if refusal is not None:
        return f"not changed: {refusal}"
    if final == raw:
        return "unchanged"
    if (blocked := unwritable_reason(toml_path)) is not None:
        return f"not changed: cannot write {toml_path}: {blocked}."
    if dry_run:
        return "would_update" if existed else "would_create"
    try:
        write_atomically(toml_path, final)
    except OSError as exc:
        return f"not changed: cannot write {toml_path}: {exc.strerror or exc}."
    return "updated" if existed else "created"


# [L0] Why A Flag Cannot Be Written Whichever Value It Asks For (None When Both Can): Checked
# Before Anything Is Written, So A Pre-Check Refusal Is Always A Write Refusal
def threshold_edit_refusal(raw: str, key: str) -> str | None:
    for enabled in (True, False):
        _, refusal = plan_threshold_edit(raw, key, enabled=enabled)
        if refusal is not None:
            return refusal
    return None


# [L1] The Text After One Flag's Edit (Original Line Endings Kept), Or The Refusal Line When The
# Edit Would Change More Than Its Own Key Or Make Invalid TOML
def plan_threshold_edit(raw: str, key: str, *, enabled: bool) -> tuple[str | None, str | None]:
    if (unsafe := unsafe_edit_reason(raw)) is not None:
        return None, refusal_line(key, unsafe)
    current, ending, _ = split_line_endings(raw)
    updated = set_threshold_text(current, key, enabled=enabled)
    parsed = tomllib.loads(current)
    legacy = key in parsed and "thresholds" not in parsed  # Why: an old top-level key
    expect = Expectation(None if legacy else "thresholds", frozenset(), ((key, enabled),))
    if (reason := guard_reason(current, updated, expect)) is not None:
        return None, refusal_line(key, reason)
    return restore_line_endings(updated, current, ending), None


# [L1] The File's Text ('' When Missing), Or A One-Line Reason It Cannot Be Read (Permission, UTF-8)
def read_threshold_text(toml_path: Path) -> tuple[str, str | None]:
    try:
        if not toml_path.is_file():
            return "", None
        return toml_path.read_bytes().decode("utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        reason = getattr(exc, "strerror", None) or exc
        return "", f"cannot read {toml_path}: {reason}."


# [L2] Why The Text Cannot Be Edited Line By Line (None When It Can): Mixed Or Unusual Line
# Breaks, Or Text That Is Not Valid TOML
def unsafe_edit_reason(raw: str) -> str | None:
    _, _, mixed = split_line_endings(raw)
    if mixed is not None:
        return mixed
    if any(mark in raw for mark in OTHER_LINE_BREAKS):
        return "it has a line break other than LF or CRLF"
    try:
        tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        return f"topdown.toml is not valid TOML: {exc}"
    return None


# [L2] topdown.toml Text With One Boolean Key Set Under [thresholds]; The Key Is Always Written
# (Never Left To The Default) So A Later Default Change Shows
def set_threshold_text(toml_text: str, key: str, *, enabled: bool) -> str:
    value_line = f"{key} = {'true' if enabled else 'false'}"
    line_pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    lines = toml_text.splitlines()
    header = next((idx for idx, row in enumerate(lines) if THRESHOLDS_HEADER.match(row)), None)
    if header is None:
        legacy = _top_level_line(lines, line_pattern)
        if legacy is not None:
            lines[legacy] = value_line
            return "\n".join(lines) + "\n"
        return _with_thresholds_table(toml_text, value_line)
    end = next(
        (idx for idx in range(header + 1, len(lines)) if TABLE_HEADER.match(lines[idx])),
        len(lines),
    )
    existing = next((idx for idx in range(header + 1, end) if line_pattern.match(lines[idx])), None)
    if existing is not None:
        lines[existing] = value_line
    else:
        lines.insert(header + 1, value_line)
    return "\n".join(lines) + "\n"


# [L3] Index Of A Wave 6 Top-Level Key Line (Before Any Table Header), Or None
def _top_level_line(lines: list[str], line_pattern: re.Pattern[str]) -> int | None:
    for index, row in enumerate(lines):
        if TABLE_HEADER.match(row):
            return None
        if line_pattern.match(row):
            return index
    return None


# [L3] Text Plus A New [thresholds] Table Holding The Given Line (Existing Text Is Kept)
def _with_thresholds_table(toml_text: str, value_line: str) -> str:
    base = toml_text.rstrip("\n")
    if not base:
        return f"[thresholds]\n{value_line}\n"
    return f"{base}\n\n[thresholds]\n{value_line}\n"
