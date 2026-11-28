"""Stable finding identity: qualified unit names and the line spans they cover (spec 11.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import NamedTuple

from topdown.core.ir.unit_names import (
    ANONYMOUS_NODES,
    EXPRESSION_NODES,
    function_name,
    line_bounds,
    qualified,
    receiver_name,
    signature,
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
FUNCTION_NODES = frozenset({"function_signature"}) | ANONYMOUS_NODES | EXPRESSION_NODES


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
    spans = tuple(span for block in parsed.blocks for span in unit_spans(block))
    return tuple(
        replace(entry, symbol=entry.symbol or _symbol_of(entry, spans)) for entry in violations
    )


# [L1] Qualified Unit Spans Of One Block In File Order, Overloads Suffixed
def unit_spans(block: ParsedBlock) -> tuple[UnitSpan, ...]:
    units: list[_Unit] = []
    counters: dict[str, int] = {}
    stack: list[tuple[TreeSitterNode, _Scope]] = [(block.root_node, MODULE_SCOPE)]
    while stack:
        node, scope = stack.pop()
        found = _classify(node, block, scope, counters)
        if found is not None:
            units.append(found[0])
            scope = found[1]
        stack.extend((child, scope) for child in reversed(node.named_children))
    return _suffix_overloads(units)


# [L2] Module-Level Categories Pin To The Module; Others Use The Innermost Unit
def _symbol_of(entry: Violation, spans: Sequence[UnitSpan]) -> str:
    if (entry.rule, entry.category) in MODULE_LEVEL_CATEGORIES:
        return MODULE_SYMBOL
    return symbol_for_line(spans, entry.line)


# [L3] Innermost Unit Containing The Line, Else The Module
def symbol_for_line(spans: Sequence[UnitSpan], line: int) -> str:
    best: UnitSpan | None = None
    for span in spans:
        if not span.start_line <= line <= span.end_line:
            continue
        if best is None or span.end_line - span.start_line <= best.end_line - best.start_line:
            best = span
    return MODULE_SYMBOL if best is None else best.symbol


# [L2] Same Qualified Name More Than Once In A Block Gains A Signature Suffix
def _suffix_overloads(units: Sequence[_Unit]) -> tuple[UnitSpan, ...]:
    seen: dict[str, int] = {}
    for unit in units:
        seen[unit.span.symbol] = seen.get(unit.span.symbol, 0) + 1
    return tuple(
        unit.span._replace(symbol=f"{unit.span.symbol}/{unit.signature}")
        if seen[unit.span.symbol] > 1 and unit.signature
        else unit.span
        for unit in units
    )


# [L2] A Unit And The Scope Its Children Live In, If This Node Is A Unit
def _classify(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope, counters: dict[str, int]
) -> tuple[_Unit, _Scope] | None:
    if node.type in TYPE_NODES:
        return _type_unit(node, block, scope)
    if node.type in block.spec.function_nodes or node.type in FUNCTION_NODES:
        return _function_unit(node, block, scope, counters)
    return None


# [L3] Type, Impl Or Module Unit; Nameless Types Stay Transparent
def _type_unit(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope
) -> tuple[_Unit, _Scope] | None:
    name, joiner = type_name(node, block.source_bytes)
    if name is None:
        return None
    symbol = qualified(scope.symbol, scope.joiner, name)
    start, end = line_bounds(node, block.spec.wrapper_nodes)
    return _Unit(UnitSpan(symbol, start, end), ""), _Scope(symbol, joiner)


# [L3] Function, Method Or Closure Unit; Unnamed Callables Become Enclosing#ordinal
def _function_unit(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope, counters: dict[str, int]
) -> tuple[_Unit, _Scope]:
    name = function_name(node, block.source_bytes)
    owner = receiver_name(node, block.source_bytes)
    if name is None:
        base = scope.symbol or MODULE_SYMBOL
        counters[base] = counters.get(base, 0) + 1
        symbol = f"{base}#{counters[base]}"
    elif owner is not None:
        symbol = qualified(owner, ".", name)
    else:
        symbol = qualified(scope.symbol, scope.joiner, name)
    start, end = line_bounds(node, block.spec.wrapper_nodes)
    unit = _Unit(UnitSpan(symbol, start, end), signature(node, block))
    return unit, _Scope(symbol, ".")
