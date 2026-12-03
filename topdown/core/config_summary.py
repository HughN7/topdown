"""The settings summary: what topdown.toml sets, each with its value and the command to change it.

Pure formatting over flat `key -> value` maps the shell built from the config dataclasses, so a
setting added to a dataclass shows up here without anyone remembering to list it. Settings still at
their defaults are counted, not listed: `topdown config show` lists them all.
"""

from __future__ import annotations

import json
import shlex
import textwrap
from collections.abc import Mapping
from typing import NamedTuple

MAX_VALUE_CHARS = 36
WRAP_WIDTH = 96
COMMAND_PREFIX = "topdown config set"
EDIT_HOW = "edit topdown.toml"
HEADING = "Settings (value; where it comes from; how to change it):"
SHOWN_HEADING = "  set in topdown.toml (* = an override also sets it for some paths):"
DEFAULTS_LINE = "  {count} settings are at their defaults; `topdown config show` lists them."
OVERRIDE_MARK = "*"
BANDS_KEY = "size_bands"
CONTINUATION_INDENT = "      "


class SettingRow(NamedTuple):
    key: str
    value: str
    source: str  # "file" (spelled in topdown.toml) or "default"
    how: str  # the exact `topdown config set` command for a settable key, else EDIT_HOW
    overridden: bool  # an [[overrides]] entry also sets it for some paths


# [L0] One Row Per Key In current; The Source Is "file" Only When The File Sets A Non-Default Value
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
        at_default = value == defaults.get(key)
        source = "file" if key in spelled and not at_default else "default"
        how = _how(key, value, settable)
        text = _value_text(key, value, defaults.get(key))
        rows.append(SettingRow(key, text, source, how, key in overridden))
    return tuple(rows)


# [L0] The Summary Lines: A Heading, The Settings The File Sets (Or Overrides), A Count Of The Rest
def summary_lines(rows: tuple[SettingRow, ...], notes: tuple[str, ...]) -> list[str]:
    shown = [row for row in rows if row.source == "file" or row.overridden]
    lines = [HEADING]
    if shown:
        lines.append(SHOWN_HEADING)
        for row in shown:
            mark = OVERRIDE_MARK if row.overridden else ""
            lines.extend(_row_lines(f"{row.key}={row.value}{mark}", row.how))
    lines.append(DEFAULTS_LINE.format(count=len(rows) - len(shown)))
    lines.extend(f"  {note}" for note in notes)
    return lines


# [L2] One Setting As Lines: The Command Stays Whole On One Line, Even When The Row Is Too Wide
def _row_lines(head: str, how: str) -> list[str]:
    one_line = f"    {head}  change: {how}"
    if len(one_line) <= WRAP_WIDTH:
        return [one_line]
    return [*_wrapped(f"{head}  change:"), f"{CONTINUATION_INDENT}{how}"]


# [L3] A Row Wrapped To The Summary Width, Continuation Lines Indented, Never Split Inside A Word
def _wrapped(text: str) -> list[str]:
    return textwrap.wrap(
        text,
        WRAP_WIDTH,
        initial_indent="    ",
        subsequent_indent=CONTINUATION_INDENT,
        break_on_hyphens=False,
        break_long_words=False,
    )


# [L1] The Exact Command For A Settable Key (The Value Written The Way `config set` Reads It)
def _how(key: str, value: object, settable: frozenset[str]) -> str:
    words = _command_value(value) if key in settable else None
    if words is None:
        return EDIT_HOW
    return f"{COMMAND_PREFIX} {key} {shlex.quote(words)}"


# [L3] The Text `config set` Takes For A Value, Or None When It Cannot Be Written That Way
def _command_value(value: object) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | str):
        return str(value)
    if not isinstance(value, list | tuple):
        return None
    readable = all(
        isinstance(item, str) and item != "" and item == item.strip() and "," not in item
        for item in value
    )
    return ",".join(str(item) for item in value) if readable else None


# [L3] A Compact Rendering Of A JSON-Ready Value: Long Lists Become A Count, Band Tables A Word
def _value_text(key: str, value: object, default: object) -> str:
    if key == BANDS_KEY:
        return "default" if value == default else "custom (see `topdown config show`)"
    if value is None:
        return "each language decides"
    if isinstance(value, (list, tuple)) and value and len(json.dumps(value)) > MAX_VALUE_CHARS:
        return f"[{len(value)} items]"
    text = json.dumps(value, separators=(",", ":"))  # ASCII-escaped: control characters never leak
    return text if len(text) <= MAX_VALUE_CHARS else text[: MAX_VALUE_CHARS - 3] + "..."
