"""Stable finding identity: qualified unit names and the line spans they cover (spec 11.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.ir.registration_units import RegistrationUnit, registration_units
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
from topdown.core.testing_scope import built_in_test_path, is_test_path
from topdown.core.ts_node import TreeSitterNode

MODULE_SYMBOL = "<module>"
TEST_ROOT = "[test] "
MODULE_LEVEL_CATEGORIES = frozenset({("CANON-01", "file-lines"), ("CANON-01", "file-target")})
MODULE_SIZE_CATEGORIES = frozenset({("CANON-01", "fn-lines"), ("CANON-01", "fn-target")})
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
    legacy_symbol: str = ""  # pre-0.11 `Enclosing#N` name, set only where it differs from symbol


class _Scope(NamedTuple):
    symbol: str
    joiner: str
    legacy: str  # the symbol the pre-0.11 numbering would give this scope


class _Unit(NamedTuple):
    span: UnitSpan
    signature: str
    legacy: str = ""


Titles = dict[tuple[int, int], RegistrationUnit]
MODULE_SCOPE = _Scope("", ".", "")


# [L0] Attach Each Finding's Enclosing Unit Symbol
def attach_symbols(
    violations: Sequence[Violation], parsed: ParsedFile, config: TopdownConfig | None = None
) -> tuple[Violation, ...]:
    block_spans: list[UnitSpan] = []
    for block in parsed.blocks:
        decision = None if config is None else is_test_path(block.file_path, config)
        block_spans.extend(unit_spans(block, decision))
    table = _line_spans(block_spans)
    starting = _starting_here(block_spans)
    return tuple(_with_symbol(entry, table, starting) for entry in violations)


# [L0] Unit Spans Under Every Test-File Decision That Names Them Differently (Fingerprints, Callers)
def decision_spans(block: ParsedBlock) -> tuple[tuple[UnitSpan, ...], ...]:
    plain = unit_spans(block, False)
    titled = unit_spans(block, True)
    return (plain,) if plain == titled else (plain, titled)


# [L1] Qualified Unit Spans Of One Block In File Order, Overloads Suffixed; `test_file` is the
# caller's test-file decision (None: the built-in path rules, for callers that have no config)
def unit_spans(block: ParsedBlock, test_file: bool | None = None) -> tuple[UnitSpan, ...]:
    units: list[_Unit] = []
    counters: dict[str, int] = {}
    titles = _titles(block, test_file)
    stack: list[tuple[TreeSitterNode, _Scope]] = [(block.root_node, MODULE_SCOPE)]
    while stack:
        node, scope = stack.pop()
        unit, scope = _classify(node, block, scope, (counters, titles))
        if unit is not None:
            units.append(unit)
        stack.extend((child, scope) for child in reversed(node.named_children))
    prefix = SVELTE_MODULE_PREFIX if block.script_kind == "module" else ""
    return tuple(
        span._replace(
            symbol=prefix + span.symbol,
            legacy_symbol=prefix + span.legacy_symbol if span.legacy_symbol else "",
        )
        for span in _finalize(units)
    )


# [L2] Registration Callbacks By Node Span, Only For Files Decided To Be Test Files
def _titles(block: ParsedBlock, test_file: bool | None) -> Titles:
    if test_file is None:
        test_file = built_in_test_path(block.file_path)
    if not test_file:
        return {}
    return {(unit.node.start_byte, unit.node.end_byte): unit for unit in registration_units(block)}


# [L2] Symbol And Old Symbol; Module-Level Categories Pin To The Module, Others The Innermost Unit
def _with_symbol(
    entry: Violation, table: dict[int, UnitSpan], starting: dict[int, UnitSpan]
) -> Violation:
    if entry.symbol and not _is_module_size(entry):
        return entry
    if (entry.rule, entry.category) in MODULE_LEVEL_CATEGORIES:
        return replace(entry, symbol=MODULE_SYMBOL)
    span = table.get(entry.line)
    shared = _shared_line(entry, span, starting)
    if shared is not None:
        return shared
    if _is_module_size(entry):  # a test file's <module> size finding: never a callback's identity
        old = "" if span is None else span.legacy_symbol or span.symbol
        return replace(
            entry, symbol=MODULE_SYMBOL, legacy_symbol=old if old != MODULE_SYMBOL else ""
        )
    if span is None:
        return replace(entry, symbol=MODULE_SYMBOL)
    return replace(entry, symbol=span.symbol, legacy_symbol=span.legacy_symbol)


# [L2] Per Line, The Largest Unit Starting There When A Test Registration Shares That Line
def _starting_here(spans: Sequence[UnitSpan]) -> dict[int, UnitSpan]:
    starting: dict[int, list[UnitSpan]] = {}
    for span in spans:
        starting.setdefault(span.start_line, []).append(span)
    largest: dict[int, UnitSpan] = {}
    for line, group in starting.items():
        if len(group) > 1 and any(span.symbol.startswith(TEST_ROOT) for span in group):
            largest[line] = max(group, key=lambda span: span.end_line - span.start_line)
    return largest


# [L3] A Size Finding On A Line Shared With A Test Registration: Named For The Largest Unit There
def _shared_line(
    entry: Violation, old: UnitSpan | None, starting: dict[int, UnitSpan]
) -> Violation | None:
    sized = (entry.rule, entry.category) in MODULE_SIZE_CATEGORIES
    if entry.symbol or not sized or entry.line not in starting:
        return None
    owner = starting[entry.line]
    before = "" if old is None else old.legacy_symbol or old.symbol  # version 2 keeps the old pick
    legacy = before if before != owner.symbol else owner.legacy_symbol
    return replace(entry, symbol=owner.symbol, legacy_symbol=legacy)


# [L3] A test file's `<module>` size finding, which the size rule names before symbols attach
def _is_module_size(entry: Violation) -> bool:
    return entry.symbol == MODULE_SYMBOL and (entry.rule, entry.category) in MODULE_SIZE_CATEGORIES


# [L2] Innermost Unit For Every Covered Line (Same Winner As symbol_for_line), One Pass
def _line_spans(spans: Sequence[UnitSpan]) -> dict[int, UnitSpan]:
    innermost: dict[int, UnitSpan] = {}
    for span in spans:
        _claim_lines(innermost, span)
    return innermost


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
    current = _finalized_symbols([(unit.span.symbol, unit.signature) for unit in units])
    old = _finalized_symbols([(unit.legacy or unit.span.symbol, unit.signature) for unit in units])
    return tuple(
        unit.span._replace(symbol=symbol, legacy_symbol="" if before == symbol else before)
        for unit, symbol, before in zip(units, current, old, strict=True)
    )


# [L3] Signature-Suffixed Symbols, Repeats Marked With Their Declaration Order
def _finalized_symbols(named: Sequence[tuple[str, str]]) -> list[str]:
    seen: dict[str, int] = {}
    symbols: list[str] = []
    for base, signature in named:
        symbol = f"{base}/{signature}" if signature else base
        seen[symbol] = seen.get(symbol, 0) + 1
        if seen[symbol] > 1:
            symbol = f"{symbol}{ORDER_MARK}{seen[symbol]}"
        symbols.append(symbol)
    return symbols


# [L2] A Unit (If Any) And The Scope Its Children Live In, When This Node Opens One
def _classify(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope, memo: tuple[dict[str, int], Titles]
) -> tuple[_Unit | None, _Scope]:
    if node.type in TYPE_NODES:
        return _type_unit(node, block, scope)
    if node.type in block.spec.function_nodes or node.type in FUNCTION_NODES:
        return _function_unit(node, block, scope, memo)
    owner = object_binding(node, block.source_bytes)
    if owner is not None:
        symbol = qualified(scope.symbol, scope.joiner, owner)
        return None, _Scope(symbol, ".", qualified(scope.legacy, scope.joiner, owner))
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
    legacy = qualified(scope.legacy, scope.joiner, name)
    start, end = line_bounds(node, block.spec.wrapper_nodes)
    return _Unit(UnitSpan(symbol, start, end), "", legacy), _Scope(symbol, joiner, legacy)


# [L3] Function, Method Or Closure Unit; Unnamed Callables Become Enclosing#ordinal
def _function_unit(
    node: TreeSitterNode, block: ParsedBlock, scope: _Scope, memo: tuple[dict[str, int], Titles]
) -> tuple[_Unit, _Scope]:
    counters, titles = memo
    name = function_name(node, block.source_bytes)
    owner = receiver_name(node, block.source_bytes)
    if name is None and is_default_export(node):
        name = DEFAULT_SYMBOL
    if name is None:
        base = scope.legacy or MODULE_SYMBOL
        counters[base] = counters.get(base, 0) + 1
        legacy = f"{base}#{counters[base]}"
        symbol = f"{scope.symbol or MODULE_SYMBOL}#{counters[base]}"
    elif owner is not None:
        symbol = legacy = qualified(owner, ".", name)
    else:
        symbol = qualified(scope.symbol, scope.joiner, name)
        legacy = qualified(scope.legacy, scope.joiner, name)
    registration = titles.get((node.start_byte, node.end_byte))
    if registration is not None:
        symbol = registration.symbol
    start, end = line_bounds(node, block.spec.wrapper_nodes)
    unit = _Unit(UnitSpan(symbol, start, end), overload_signature(node, block), legacy)
    return unit, _Scope(symbol, ".", legacy)
