"""Code lines owned by test registrations: each callback's own lines, and the module's claim.

A registration call (`it('x', () => { ... })`) hides its callback body and its scaffolding lines
(call start, callback opening, title and closing lines) from the unit that contains it. A line
that also holds code outside the registrations stays counted in that unit, and an argument table
between the scaffolding lines is never hidden. Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.ir.registration_units import RegistrationUnit, registration_units
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.rules.body_lines import body_line_set
from topdown.core.rules.registration_frame import Span, owned_spans

NO_CODE_PREFIXES = (b"//", b"/*")
PUNCTUATION = b" \t\r;,"
TOP = -1

OwnLines = tuple[tuple[RegistrationUnit, frozenset[int]], ...]


# [L0] Each Registration's Own Code Lines, And The Lines The Module Unit Must Not Count
def registration_lines(block: ParsedBlock) -> tuple[OwnLines, frozenset[int]]:
    units = registration_units(block)
    entries = [
        FunctionEntry(unit.symbol, unit.node, unit.start_line, unit.end_line) for unit in units
    ]
    bodies = [body_line_set(block, entry) for entry in entries]
    siblings: dict[int, list[int]] = {}
    for index, unit in enumerate(units):
        siblings.setdefault(unit.parent, []).append(index)
    hidden: dict[int, frozenset[int]] = {}
    for parent, positions in siblings.items():
        group = [(units[position], bodies[position]) for position in positions]
        hidden[parent] = _hidden_lines(block, group)
    owned = tuple(
        (unit, body - hidden.get(index, frozenset()))
        for index, (unit, body) in enumerate(zip(units, bodies, strict=True))
    )
    return owned, hidden.get(TOP, frozenset())


# [L1] Lines Of Sibling Registrations (Body And Scaffolding) That Hold No Code Of The Container's
def _hidden_lines(
    block: ParsedBlock, group: Sequence[tuple[RegistrationUnit, frozenset[int]]]
) -> frozenset[int]:
    spans: list[Span] = []
    candidates: set[int] = set()
    for unit, body in group:
        spans.extend(owned_spans(unit))
        candidates.update(body)
    edges = _edge_columns(spans)
    for start, end in spans:
        candidates.update(range(start[0] + 1, end[0] + 2))
    hidden: set[int] = set()
    for line in candidates:
        if line not in edges or not _has_other_code(block, line, edges[line]):
            hidden.add(line)
    return frozenset(hidden)


# [L2] Owned Byte Columns On The Lines Where A Span Starts Or Ends (Interior Lines Need None)
def _edge_columns(spans: Sequence[Span]) -> dict[int, list[tuple[int, int]]]:
    edges: dict[int, list[tuple[int, int]]] = {}
    for start, end in spans:
        if start[0] == end[0]:
            edges.setdefault(start[0] + 1, []).append((start[1], end[1]))
            continue
        edges.setdefault(start[0] + 1, []).append((start[1], -1))
        edges.setdefault(end[0] + 1, []).append((0, end[1]))
    return edges


# [L3] True When The Line Holds Code Outside The (Start, End) Byte Columns Registrations own
def _has_other_code(block: ParsedBlock, line: int, spans: Sequence[tuple[int, int]]) -> bool:
    text = block.raw_lines[line - 1].encode("utf-8")
    kept = bytearray()
    cursor = 0
    for start, end in sorted(spans):
        kept += text[cursor:start]
        cursor = len(text) if end < 0 else max(cursor, end)
    kept += text[cursor:]
    rest = bytes(kept).strip(PUNCTUATION)
    return bool(rest) and not rest.startswith(NO_CODE_PREFIXES)
