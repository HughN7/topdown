"""The settings summary: every setting with its value, where it came from and how to change it.

Pure formatting over flat `key -> value` maps the shell built from the config dataclasses, so a
setting added to a dataclass shows up here without anyone remembering to list it.
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import Mapping
from typing import NamedTuple

MAX_VALUE_CHARS = 36
WRAP_WIDTH = 96
SET_HOW = "set"
EDIT_HOW = "edit"
HEADING = "Settings (value; where it comes from; how to change it):"
GROUP_TITLES: dict[tuple[str, str], str] = {
    ("file", SET_HOW): "set in topdown.toml (change: `topdown config set KEY VALUE`)",
    ("file", EDIT_HOW): "set in topdown.toml (change: edit topdown.toml)",
    ("default", SET_HOW): "defaults (change: `topdown config set KEY VALUE`)",
    ("default", EDIT_HOW): "defaults (change: edit topdown.toml)",
}
OVERRIDE_MARK = "*"
BANDS_KEY = "size_bands"


class SettingRow(NamedTuple):
    key: str
    value: str
    source: str  # "file" (spelled in topdown.toml) or "default"
    how: str  # SET_HOW when `topdown config set` really writes it, else EDIT_HOW
    overridden: bool  # an [[overrides]] entry also sets it for some paths


# [L0] One Row Per Key In current; The Source Is "file" When The File Spells The Key
def build_rows(
    current: Mapping[str, object],
    defaults: Mapping[str, object],
    spelled: frozenset[str],
    *,
    overridden: frozenset[str],
    settable: frozenset[str],
) -> tuple[SettingRow, ...]:
    rows: list[SettingRow] = []
    for key, value in current.items():
        source = "file" if key in spelled else "default"
        how = SET_HOW if key in settable else EDIT_HOW
        text = _value_text(key, value, defaults.get(key))
        rows.append(SettingRow(key, text, source, how, key in overridden))
    return tuple(rows)


# [L0] The Summary Lines: A Heading, Up To Four Wrapped Groups, Then The Rules And Overrides Notes
def summary_lines(rows: tuple[SettingRow, ...], notes: tuple[str, ...]) -> list[str]:
    lines = [HEADING]
    for (source, how), title in GROUP_TITLES.items():
        members = [row for row in rows if (row.source, row.how) == (source, how)]
        if not members:
            continue
        marks = [OVERRIDE_MARK if row.overridden else "" for row in members]
        body = ", ".join(
            f"{row.key}={row.value}{mark}" for row, mark in zip(members, marks, strict=True)
        )
        lines.append(f"  {title}:")
        lines.extend(
            textwrap.wrap(body, WRAP_WIDTH, initial_indent="    ", subsequent_indent="    ")
        )
    lines.extend(f"  {note}" for note in notes)
    return lines


# [L3] A Compact Rendering Of A JSON-Ready Value: Long Lists Become A Count, Band Tables A Word
def _value_text(key: str, value: object, default: object) -> str:
    if key == BANDS_KEY:
        return "default" if value == default else "custom (see `topdown config show`)"
    if value is None:
        return "adapter default"
    if isinstance(value, list) and value and len(json.dumps(value)) > MAX_VALUE_CHARS:
        return f"[{len(value)} items]"
    text = json.dumps(value, separators=(",", ":"))  # ASCII-escaped: control characters never leak
    return text if len(text) <= MAX_VALUE_CHARS else text[: MAX_VALUE_CHARS - 3] + "..."
