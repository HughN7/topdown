"""Stable finding identity: qualified unit names and the line spans they cover (spec 11.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import NamedTuple

from topdown.core.ir.unit_names import (
    ANONYMOUS_NODES,
    EXPRESSION_NODES,
    SIGNATURE_NODES,
    function_name,
    is_default_export,
    line_bounds,
    object_binding,
    overload_signature,
    qualified,
    receiver_name,
    type_name,
)
from topdown.core.models import ParsedBlock, ParsedFile, Violation
from topdown.core.ts_node import TreeSitterNode

MODULE_SYMBOL = "<module>"
MODULE_LEVEL_CATEGORIES = frozenset({("CANON-01", "file-lines"), ("CANON-01", "file-target")})
TYPE_NODES = frozenset(
    {
        "class_definition",
        "class_declaration",
        "abstract_class_declaration",
        "interface_declaration",
        "class",
        "struct_item",
        "enum_item",
        "trait_item",
        "impl_item",
        "mod_item",
        "protocol_declaration",
        "type_spec",
    }
)
FUNCTION_NODES = SIGNATURE_NODES | ANONYMOUS_NODES | EXPRESSION_NODES
DEFAULT_SYMBOL = "default"
SVELTE_MODULE_PREFIX = "module:"
ORDER_MARK = "~"


class UnitSpan(NamedTuple):
    symbol: str
    start_line: int
    end_line: int


class _Scope(NamedTuple):
    symbol: str
    joiner: str


class _Unit(NamedTuple):
    span: UnitSpan
    signature: str


MODULE_SCOPE = _Scope("", ".")


# [L0] Attach Each Finding's Enclosing Unit Symbol
def attach_symbols(violations: Sequence[Violation], parsed: ParsedFile) -> tuple[Violation, ...]:
    block_spans: list[UnitSpan] = []
    for block in parsed.blocks:
        block_spans.extend(unit_spans(block))
    table = _line_symbols(block_spans)
    return tuple(
        replace(entry, symbol=entry.symbol or _symbol_of(entry, table)) for entry in violations
    )


# [L1] Qualified Unit Spans Of One Block In File Order, Overloads Suffixed
def unit_spans(block: ParsedBlock) -> tuple[UnitSpan, ...]:
    units: list[_Unit] = []
    counters: dict[str, int] = {}
    stack: list[tuple[TreeSitterNode, _Scope]] = [(block.root_node, MODULE_SCOPE)]
    while stack:
        node, scope = stack.pop()
        unit, scope = _classify(node, block, scope, counters)
        if unit is not None:
            units.append(unit)
        stack.extend((child, scope) for child in reversed(node.named_children))
    prefix = SVELTE_MODULE_PREFIX if block.script_kind == "module" else ""
    return tuple(span._replace(symbol=prefix + span.symbol) for span in _finalize(units))


# [L2] Module-Level Categories Pin To The Module; Others Use The Innermost Unit
def _symbol_of(entry: Violation, table: dict[int, str]) -> str:
    if (entry.rule, entry.category) in MODULE_LEVEL_CATEGORIES:
        return MODULE_SYMBOL
    return table.get(entry.line, MODULE_SYMBOL)


# [L2] Innermost Unit Symbol For Every Covered Line (Same Winner As symbol_for_line), One Pass
def _line_symbols(spans: Sequence[UnitSpan]) -> dict[int, str]:
    innermost: dict[int, UnitSpan] = {}
    for span in spans:
        _claim_lines(innermost, span)
    return {line: span.symbol for line, span in innermost.items()}


# [L3] Give The Span Every Line Where It Is No Larger Than The Current Holder
def _claim_lines(innermost: dict[int, UnitSpan], span: UnitSpan) -> None:
    size = span.end_line - span.start_line
    for line in range(span.start_line, span.end_line + 1):
        held = innermost.get(line)
        if held is None or size <= held.end_line - held.start_line:
            innermost[line] = span


# [L3] Innermost Unit Containing The Line, Else The Module
def symbol_for_line(spans: Sequence[UnitSpan], line: int) -> str:
    best: UnitSpan | None = None
    for span in spans:
        if not span.start_line <= line <= span.end_line:
            continue
        if best is None or span.end_line - span.start_line <= best.end_line - best.start_line:
            best = span
    return MODULE_SYMBOL if best is None else best.symbol


# [L2] Overloadable Units Always Carry Their Signature; Repeated Names Gain A Declaration Order
def _finalize(units: Sequence[_Unit]) -> tuple[UnitSpan, ...]:
    seen: dict[str, int] = {}
    spans: list[UnitSpan] = []
    for unit in units:
        symbol = f"{unit.span.symbol}/{unit.signature}" if unit.signature else unit.span.symbol
        seen[symbol] = seen.get(symbol, 0) + 1
        if seen[symbol] > 1:
            symbol = f"{symbol}{ORDER_MARK}{seen[symbol]}"
        spans.append(unit.span._replace(symbol=symbol))
    return tuple(spans)


# [L2] A Unit (If Any) And The Scope Its Children Live In, When This Node Opens One
def _classify(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope, counters: dict[str, int]
) -> tuple[_Unit | None, _Scope]:
    if node.type in TYPE_NODES:
        return _type_unit(node, block, scope)
    if node.type in block.spec.function_nodes or node.type in FUNCTION_NODES:
        return _function_unit(node, block, scope, counters)
    owner = object_binding(node, block.source_bytes)
    if owner is not None:
        return None, _Scope(qualified(scope.symbol, scope.joiner, owner), ".")
    return None, scope


# [L3] Type, Impl Or Module Unit; Nameless Default Export Is `default`
def _type_unit(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope
) -> tuple[_Unit | None, _Scope]:
    name, joiner = type_name(node, block.source_bytes)
    if name is None and is_default_export(node):
        name = DEFAULT_SYMBOL
    if name is None:
        return None, scope
    symbol = qualified(scope.symbol, scope.joiner, name)
    start, end = line_bounds(node, block.spec.wrapper_nodes)
    return _Unit(UnitSpan(symbol, start, end), ""), _Scope(symbol, joiner)


# [L3] Function, Method Or Closure Unit; Unnamed Callables Become Enclosing#ordinal
def _function_unit(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope, counters: dict[str, int]
) -> tuple[_Unit, _Scope]:
    name = function_name(node, block.source_bytes)
    owner = receiver_name(node, block.source_bytes)
    if name is None and is_default_export(node):
        name = DEFAULT_SYMBOL
    if name is None:
        base = scope.symbol or MODULE_SYMBOL
        counters[base] = counters.get(base, 0) + 1
        symbol = f"{base}#{counters[base]}"
    elif owner is not None:
        symbol = qualified(owner, ".", name)
    else:
        symbol = qualified(scope.symbol, scope.joiner, name)
    start, end = line_bounds(node, block.spec.wrapper_nodes)
    unit = _Unit(UnitSpan(symbol, start, end), overload_signature(node, block))
    return unit, _Scope(symbol, ".")
