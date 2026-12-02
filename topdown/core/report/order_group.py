"""Printed text only: one line per CANON-01/order caller, listing every helper (pure).

Counts, blocking, JSON and finding identity never pass through here. The caller's identity is
its structured fields (path, line, level, category). Its name and each helper's line come from
the message, which is the last resort: a message that does not match its direction's template
renders alone, unchanged.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import NamedTuple

from topdown.core.config_order import OrderDirection
from topdown.core.models import Violation
from topdown.core.report.warn_select import finding_line
from topdown.core.rules.canon01_order import ORDER_MESSAGES

ORDER_RULE = "CANON-01"
ORDER_CATEGORY = "order"
# Characters that end a line for any reader (str.splitlines): a name holding one is never grouped.
LINE_BREAKS = "\n\r\x0b\x0c\x1c\x1d\x1e\x85  "
PLACEHOLDER = re.compile(r"\{(name|callee|line)\}")
CAPTURE = {"name": f"[^{LINE_BREAKS}]*", "callee": f"[^{LINE_BREAKS}]*", "line": "[0-9]+"}
# One fix hint per caller. It never claims one move fixes every helper: moving the caller up can
# break its own caller's order, so that claim is not always true.
GROUP_HINT: dict[OrderDirection, str] = {
    "callers-first": "move each helper below '{name}' for top-down order.",
    "callees-first": "move each helper above '{name}' for callees-first order.",
}


class _Helper(NamedTuple):
    callee: str
    line: int  # The helper's own definition line (the `(line N)` in its message)


class _OrderUnit(NamedTuple):
    direction: OrderDirection
    name: str
    helper: _Helper


class _Key(NamedTuple):
    path: str
    line: int  # The caller's start line: a structured field, not a message parse
    name: str
    level: str
    direction: OrderDirection


# [L0] One Line Per Caller Listing Every Helper; A Caller With One Helper Renders As Before
def group_by_caller(
    findings: Sequence[Violation], render: Callable[[Violation], str] = finding_line
) -> list[str]:
    units = [_parse(entry) for entry in findings]
    groups = _groups_by_index(findings, units)
    lines: list[str] = []
    for index, entry in enumerate(findings):
        unit = units[index]
        if unit is None:
            lines.append(render(entry))
            continue
        members = groups[_key(entry, unit)]
        if len(members) == 1:
            lines.append(render(entry))
        elif members[0] == index:
            listed = ", ".join(
                f"{units[member].helper.callee}@{units[member].helper.line}" for member in members
            )
            hint = GROUP_HINT[unit.direction].format(name=unit.name)
            message = f"'{unit.name}' calls {len(members)} helpers: {listed} -> {hint}"
            lines.append(render(replace(entry, message=message)))
    return lines


# [L1] Indexes Of Each Caller's Findings, Keyed By The Caller's Identity, In Finding Order
def _groups_by_index(
    findings: Sequence[Violation], units: Sequence[_OrderUnit | None]
) -> dict[_Key, list[int]]:
    groups: dict[_Key, list[int]] = {}
    for index, (entry, unit) in enumerate(zip(findings, units, strict=True)):
        if unit is not None:
            groups.setdefault(_key(entry, unit), []).append(index)
    return groups


# [L2] The Identity Of A Caller: Same Path, Caller Line, Name, Level And Direction
def _key(entry: Violation, unit: _OrderUnit) -> _Key:
    return _Key(entry.path, entry.line, unit.name, entry.level, unit.direction)


# [L2] A Structured Order Finding Whose Message Matches One Direction's Template, Else None
def _parse(entry: Violation) -> _OrderUnit | None:
    if entry.rule != ORDER_RULE or entry.category != ORDER_CATEGORY:
        return None
    for direction, pattern in _PATTERNS.items():
        found = pattern.fullmatch(entry.message)
        if found is not None:
            helper = _Helper(found["callee"], int(found["line"]))
            return _OrderUnit(direction, found["name"], helper)
    return None


# [L3] A Regex For One Message Template: Each Placeholder Captured Once, Repeats Back-Referenced
def _pattern(template: str) -> re.Pattern[str]:
    pieces: list[str] = []
    seen: set[str] = set()
    cursor = 0
    for found in PLACEHOLDER.finditer(template):
        pieces.append(re.escape(template[cursor : found.start()]))
        key = found.group(1)
        pieces.append(f"(?P={key})" if key in seen else f"(?P<{key}>{CAPTURE[key]})")
        seen.add(key)
        cursor = found.end()
    pieces.append(re.escape(template[cursor:]))
    return re.compile("".join(pieces))


_PATTERNS: dict[OrderDirection, re.Pattern[str]] = {
    direction: _pattern(template) for direction, template in ORDER_MESSAGES.items()
}
