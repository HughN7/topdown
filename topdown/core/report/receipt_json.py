"""`--receipt --json` payload: honest per-function verification surface (pure).

Tier tags are depth claims, not proof of purity: a function tagged `[L1]` can still call
`fetch`. So `needs_unmocked_run` comes from observed I/O signals; a tag never lowers it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.models import FunctionEntry, ParsedBlock, ParsedFile, Violation
from topdown.core.report.narrow import dict_rows, items
from topdown.core.report.outline import owned_members
from topdown.core.report.receipt import ReceiptStats
from topdown.core.report.schema import SCHEMA_VERSION
from topdown.core.report.xray import xray_payload
from topdown.core.report.xray_signals import NAMED_DEF_SCOPES, collect_call_sites
from topdown.core.rule_levels import has_blocking
from topdown.core.specs import matches_io_import

RECEIPT_JSON_VERSION = 1
# Bare I/O entry points that need no import (a lower bound, never a purity proof).
GLOBAL_IO_CALLS: dict[str, frozenset[str]] = {
    "python": frozenset({"open", "input"}),
    "typescript": frozenset({"fetch", "XMLHttpRequest", "WebSocket", "EventSource"}),
    "tsx": frozenset({"fetch", "XMLHttpRequest", "WebSocket", "EventSource"}),
    "javascript": frozenset({"fetch", "XMLHttpRequest", "WebSocket", "EventSource"}),
}
_SEGMENT_SPLIT = re.compile(r"\.|::|/|->")


class FunctionKey(NamedTuple):
    """One function's identity inside a file: qualified name and start line."""

    name: str
    start_line: int


class Unit(NamedTuple):
    """One function or class member with the block it sits in (owner is None for top level)."""

    block: ParsedBlock
    owner: str | None
    entry: FunctionEntry


# The `--receipt --json` Document (Statuses Mirror The Exit Codes; Never Edits Anything)
def receipt_json_payload(
    stats: ReceiptStats,
    violations: Sequence[Violation],
    parsed_groups: Sequence[tuple[Sequence[ParsedFile], tuple[str, ...]]],
    *,
    blocked: bool,
) -> dict[str, object]:
    payload = _header(stats, violations, blocked=blocked)
    functions: list[dict[str, object]] = []
    for parsed_files, extra_io in parsed_groups:
        for parsed in parsed_files:
            functions.extend(file_function_rows(parsed, extra_io))
    payload["functions"] = functions
    return payload


# Status, Completeness, Scopes, Parse Errors, Summary And Optional Baseline Counts
# status: block mirrors exit 1; warn is warnings or a partial parse; clean otherwise.
# complete: only when every analyzed file parsed fully (no parse errors, no partial files).
def _header(
    stats: ReceiptStats, violations: Sequence[Violation], *, blocked: bool
) -> dict[str, object]:
    blocks = sum(1 for entry in violations if entry.level == "block")
    status = "clean"
    if violations or stats.parse_errors:
        status = "warn"
    if blocked or has_blocking(violations):
        status = "block"
    header: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "version": RECEIPT_JSON_VERSION,
        "status": status,
        "complete": not stats.parse_errors and stats.coverage.files_partial == 0,
        "partial_scopes": list(stats.coverage.partial_scopes),
        "parse_errors": list(stats.parse_errors),
        "violations_summary": {"block": blocks, "warn": len(violations) - blocks},
    }
    if stats.baseline_suppressed is not None:
        header["baseline"] = {"known": stats.baseline_suppressed, "new": len(violations)}
    return header


# One Row Per Function And Class Member In A File
def file_function_rows(
    parsed: ParsedFile, extra_io_imports: tuple[str, ...]
) -> list[dict[str, object]]:
    xray_rows = _xray_rows_by_key(xray_payload(parsed, extra_io_imports=extra_io_imports))
    rows: list[dict[str, object]] = []
    for unit in _units_of(parsed):
        name = unit.entry.name if unit.owner is None else f"{unit.owner}.{unit.entry.name}"
        xray_row = xray_rows.get(FunctionKey(name, unit.entry.start_line))
        if xray_row is None:
            continue
        prefixes = unit.block.spec.default_io_imports + extra_io_imports
        rows.append(_function_row(unit, xray_row, path=parsed.rel_posix_path, prefixes=prefixes))
    return sorted(rows, key=lambda row: (int(str(row["start_line"])), str(row["name"])))


# The Receipt Row For One Function
def _function_row(
    unit: Unit, xray_row: dict[str, object], *, path: str, prefixes: tuple[str, ...]
) -> dict[str, object]:
    tier = xray_row.get("declared_tier")
    signals = _io_call_signals(unit, prefixes) + _xray_signals(xray_row)
    signals.sort(key=lambda signal: (int(str(signal["line"])), str(signal["kind"])))
    row: dict[str, object] = {"path": path, "name": xray_row["name"]}
    if unit.owner is not None:
        row["owner"] = unit.owner
    row.update(
        {
            "start_line": unit.entry.start_line,
            "end_line": unit.entry.end_line,
            "declared_tier": tier,
            "declared_surface": _declared_surface(tier),
            "io_signals": signals,
            "needs_unmocked_run": bool(signals) or tier == "L0",
        }
    )
    return row


# X-Ray Rows Of A File Payload, Keyed By Qualified Name And Start Line
def _xray_rows_by_key(payload: dict[str, object]) -> dict[FunctionKey, dict[str, object]]:
    rows: dict[FunctionKey, dict[str, object]] = {}
    for group in ("functions", "members"):
        for row in dict_rows(payload.get(group)):
            rows[FunctionKey(str(row["name"]), int(str(row["start_line"])))] = row
    return rows


# Top-Level Functions (No Owner) Then Class Members (With Owner) Of Every Block
def _units_of(parsed: ParsedFile) -> list[Unit]:
    units: list[Unit] = []
    for block in parsed.blocks:
        units.extend(Unit(block, None, entry) for entry in block.top_functions)
        units.extend(Unit(block, owner, entry) for owner, entry in owned_members(block))
    return units


# pure_tagged For L1-L3, io_tagged For L0, untagged When No Tag Was Declared
def _declared_surface(tier: object) -> str:
    if tier is None:
        return "untagged"
    return "io_tagged" if tier == "L0" else "pure_tagged"


# Awaits, Error Sites And Unknown Edges From The X-Ray Row, As Signals
def _xray_signals(xray_row: dict[str, object]) -> list[dict[str, object]]:
    signals: list[dict[str, object]] = [
        {"kind": "await", "line": line, "detail": ""} for line in items(xray_row["await_lines"])
    ]
    for site in dict_rows(xray_row["error_sites"]):
        signals.append({"kind": "error-site", "line": site["line"], "detail": site["kind"]})
    for edge in dict_rows(xray_row["unknown_edges"]):
        signals.append({"kind": "unknown-edge", "line": edge["line"], "detail": edge["detail"]})
    return signals


# Calls Into An I/O Import (By Its Local Names) Or A Bare I/O Entry Point
def _io_call_signals(unit: Unit, prefixes: tuple[str, ...]) -> list[dict[str, object]]:
    block = unit.block
    aliases: set[str] = set()
    for _, target in block.imports:
        if not matches_io_import(target, prefixes):
            continue
        segments = [part for part in _SEGMENT_SPLIT.split(target.removeprefix("node:")) if part]
        aliases.update(segments[:1] + segments[-1:])
    bare = GLOBAL_IO_CALLS.get(block.spec.name, frozenset())
    stop_types = block.spec.function_nodes | NAMED_DEF_SCOPES
    sites = collect_call_sites(
        unit.entry.node, block.source_bytes, spec=block.spec, stop_types=stop_types
    )
    signals: list[dict[str, object]] = []
    for line, text in sites:
        is_io = matches_io_import(text, prefixes) or text in bare
        if is_io or _SEGMENT_SPLIT.split(text)[0] in aliases:
            signals.append({"kind": "io-call", "line": line, "detail": text})
    return signals
