"""CANON-05: control-flow shape (nesting, nested fns, nested ternaries) plus complexity measure."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.bands import band_for
from topdown.core.config import TopdownConfig
from topdown.core.ir.symbols import collect_block_functions, collect_member_functions
from topdown.core.ir.zig_nodes import zig_generic_function
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import (
    CcHotspot,
    FunctionEntry,
    ParsedBlock,
    ParsedFile,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.roles.nesting import (
    is_cfg_gated_decl,
    is_function_value,
    is_gnu_elvis,
    is_grouping_paren,
    is_member_scope,
    is_nested_fn_decl,
)
from topdown.core.rules.canon01_size import (
    MODULE_UNIT_NAME,
    module_entry_statements,
    module_unit_lines,
    zig_test_entries,
)
from topdown.core.rules.canon05_cognitive import cognitive_complexity
from topdown.core.rules.rule_types import BlockRule, PlainBlockRule
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

CONDITIONAL_NODES = frozenset({"conditional_expression", "ternary_expression"})
ELSE_PARENTS = frozenset({"else_clause", "elif_clause", "if_statement"})
VIEW_BUILDER_BRANCH_NODES = frozenset({"if_statement", "switch_statement"})
SOME_BUILDER_TYPE = re.compile(r":\s*some\s+(?:\w+\.)*(?:View|Scene)\s*")
NESTED_TERNARY_MESSAGE = (
    "Nested ternary expression is banned -> replace with flat if/return guard clauses."
)
CHAIN_TERNARY_MESSAGE = (
    "Ternary else-chain with 3 or more conditions is banned -> use switch/match or a lookup table."
)
# A flat chain may hold this many conditions. The next one flags, at the chain's head.
MAX_CHAIN_CONDITIONS = 2
NESTING_WARN_REMEDIES = (
    "Try in order: (1) guard clause / early return, (2) lookup table or match, "
    "(3) split out one cohesive step of 6+ lines with a domain name."
)
NESTING_BLOCK_REMEDIES = (
    "Try in order: (1) guard clause / early return, (2) lookup table or match, "
    "(3) extract one cohesive step of 6+ lines with a domain name."
)


class FunctionMeasure(NamedTuple):
    """Cognitive complexity, source lines, and complexity mass for one function."""

    path: str
    name: str
    line: int
    cc: int
    sloc: int
    mass: float


class _Unit(NamedTuple):
    """One nesting unit: its finding name and line, the nodes its body holds, its builder flag."""

    name: str
    line: int
    roots: Sequence[TreeSitterNode]
    flat: bool


# [L0] CANON-05/nesting-depth: Control Nesting Above The nesting_depth Target (Up To Its Max)
def check_nesting_depth(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    band = band_for(config.thresholds.bands, "nesting_depth", block.spec.name)
    found: list[Violation] = []
    for unit in _units(block):
        depth = _inspect_roots(unit.roots, block.spec, flat_branches=unit.flat)
        if band.target < depth <= band.max:
            message = _depth_message(
                unit.name, depth, f"target {band.target}", remedies=NESTING_WARN_REMEDIES
            )
            found.append(_flow(block, unit.line, "nesting-depth", message=message))
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-05/nesting-max: Control Nesting Above The nesting_depth Max
def check_nesting_max(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    band = band_for(config.thresholds.bands, "nesting_depth", block.spec.name)
    found: list[Violation] = []
    for unit in _units(block):
        depth = _inspect_roots(unit.roots, block.spec, flat_branches=unit.flat)
        if depth > band.max:
            message = _depth_message(
                unit.name, depth, f"cap {band.max}", remedies=NESTING_BLOCK_REMEDIES
            )
            found.append(_flow(block, unit.line, "nesting-max", message=message))
    return RuleOutcome(tuple(found), frozenset())


# [L1] Every Nesting Unit: Each Function (Body Roots, Builder Flag), Then The Module Unit
def _units(block: ParsedBlock) -> list[_Unit]:
    adapter = adapter_for(block.spec.name)
    rows = [
        _Unit(
            entry.name,
            entry.start_line,
            entry.node.named_children,
            _is_view_builder(entry.node, adapter),
        )
        for entry in function_roots(block)
    ]
    tests = [
        _Unit(entry.name, entry.start_line, entry.node.named_children, flat=False)
        for entry in zig_test_entries(block)
    ]
    module = _Unit(
        MODULE_UNIT_NAME,
        module_unit_lines(block, adapter)[1],
        module_entry_statements(block, adapter),
        flat=False,
    )
    return [*rows, *tests, module]


# [L0] CANON-05/nested-fn: Named Function Declared Inside A Function
def check_nested_fn(block: ParsedBlock) -> RuleOutcome:
    message = "Nested function declaration inside a function is banned -> lift to module top level."
    # A has_error entry is a partial tree. Tree-sitter recovery can wrap clean-looking declarations
    # around an ERROR node, so nothing nested inside such an entry is trustworthy.
    found = [
        _flow(block, line, "nested-fn", message=message)
        for entry in (*block.top_functions, *block.member_functions)
        if not entry.node.has_error
        for line in _nested_fn_lines(entry.node.named_children, block.spec)
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-05/nested-ternary: Conditional Expression Directly Containing Another, Or A Flat Chain
# Of More Than MAX_CHAIN_CONDITIONS Conditions
def check_nested_ternary(block: ParsedBlock) -> RuleOutcome:
    found = [
        _flow(block, line, "nested-ternary", message=message)
        for line, message in _nested_ternary_findings(block.root_node, block.spec.name)
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L0] Functions Whose Cognitive Complexity Exceeds max_complexity (Sorted By Line, Name)
def collect_cc_hotspots(parsed: ParsedFile, config: TopdownConfig) -> tuple[CcHotspot, ...]:
    limit = config.thresholds.max_complexity
    rows = select_hotspots(measure_file_functions(parsed), limit)
    return tuple(CcHotspot(row.path, row.name, row.line, row.cc) for row in rows)


# [L0] Total Complexity Mass (sum of cognitive * sqrt(sloc)) Of Every Function In The File
def complexity_mass(parsed: ParsedFile) -> float:
    return round(sum(row.mass for row in measure_file_functions(parsed)), 2)


# [L1] Lines Of Named Function Declarations Under A Function Body. Inside A Member Scope (A Type Or
# Module Declared In The Body) A Named Function Is A Method: Not Flagged, But Its Body Is Searched.
# A `#[cfg(..)]`-gated declaration is a platform shim: not flagged, but its body is searched.
def _nested_fn_lines(roots: Sequence[TreeSitterNode], spec: LanguageSpec) -> list[int]:
    lines: list[int] = []
    stack: list[tuple[TreeSitterNode, bool]] = [(node, False) for node in roots]
    while stack:
        node, in_member = stack.pop()
        flagged = (
            is_nested_fn_decl(node, spec.name)
            and not in_member
            and not is_cfg_gated_decl(node, spec.name)
        )
        if flagged:
            lines.append(node.start_point[0] + 1)
        else:
            stack.extend(_search_children(node, spec, in_member))
    return sorted(lines)


# [L2] Children To Search For Nested Functions, Each Tagged With Whether It Sits In A Member Scope
def _search_children(
    node: TreeSitterNode, spec: LanguageSpec, in_member: bool
) -> list[tuple[TreeSitterNode, bool]]:
    if is_member_scope(node, spec.name):
        return [(child, True) for child in node.named_children]
    # A function body is a function scope again, so nothing below it is a method. That covers a
    # method (a named declaration in a member scope), a non-declaration function node such as a JS
    # method_definition or a Swift init, and a closure held directly by a type.
    opens_body = (
        node.type in spec.function_nodes
        or is_nested_fn_decl(node, spec.name)
        or is_function_value(node, spec.name)
    )
    return [(child, in_member and not opens_body) for child in node.named_children]


# [L1] (Line, Message) Of Each Nested-Ternary Finding, At The Outermost Ternary Of Its Tree. A
# Ternary Nests When Another Sits In Its Condition Or Consequence. A flat else-chain continues at
# the same level: it is flagged once, at its head, only past MAX_CHAIN_CONDITIONS. Nothing below a
# flagged ternary is flagged again; a call or other expression in between starts a new tree.
def _nested_ternary_findings(root: TreeSitterNode, language: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    stack: list[tuple[TreeSitterNode, bool, bool]] = [(root, False, False)]
    while stack:
        node, covered, linked = stack.pop()
        if not _is_ternary(node, language):
            stack.extend((child, False, False) for child in node.named_children)
            continue
        nested = not covered and _has_nested_operand(node, language)
        chained = not (covered or nested or linked) and (
            _chain_size(node, language) > MAX_CHAIN_CONDITIONS
        )
        if nested or chained:
            message = NESTED_TERNARY_MESSAGE if nested else CHAIN_TERNARY_MESSAGE
            found.append((node.start_point[0] + 1, message))
        stack.extend(_operand_visits(node, covered or nested or chained, language))
    return sorted(found)


# [L2] True When A Condition Or Consequence Operand (Parentheses Stripped) Is A Ternary. The last
# operand is the alternative and never nests. An operand that continues a flat chain does not nest
# either (see `_continues_chain`), so only a parenthesized condition or a consequence nests.
def _has_nested_operand(node: TreeSitterNode, language: str) -> bool:
    operands = node.named_children
    return any(
        _is_ternary(_unwrap_parens(child, language), language)
        and not _continues_chain(index, operands, language)
        for index, child in enumerate(operands[:-1])
    )


# [L2] Number Of Ternaries In The Flat Chain Headed By A Ternary (One Condition Per Ternary)
def _chain_size(head: TreeSitterNode, language: str) -> int:
    size = 0
    stack = [head]
    while stack:
        node = stack.pop()
        size += 1
        operands = node.named_children
        links = [_unwrap_parens(child, language) for child in operands]
        stack.extend(
            link
            for index, link in enumerate(links)
            if _is_ternary(link, language) and _continues_chain(index, operands, language)
        )
    return size


# [L2] One Visit Per Operand Of A Ternary: A Ternary Operand Carries Whether It Continues The Chain
def _operand_visits(
    node: TreeSitterNode, inside: bool, language: str
) -> list[tuple[TreeSitterNode, bool, bool]]:
    operands = node.named_children
    visits: list[tuple[TreeSitterNode, bool, bool]] = []
    for index, child in enumerate(operands):
        operand = _unwrap_parens(child, language)
        if _is_ternary(operand, language):
            visits.append((operand, inside, _continues_chain(index, operands, language)))
        else:
            visits.append((child, False, False))
    return visits


# [L3] True When The Operand At `index` Continues A Flat Chain Instead Of Nesting: the else operand
# (the last one), or an unparenthesized condition (the first one). No grammar takes a bare ternary
# as a condition, except tree-sitter-swift: it reads `a ? 1 : b ? 2 : 3` left-associatively, as
# `(a ? 1 : b) ? 2 : 3`. Python's first operand is its consequence, never a bare ternary.
def _continues_chain(index: int, operands: Sequence[TreeSitterNode], language: str) -> bool:
    if index == len(operands) - 1:
        return True
    return index == 0 and not is_grouping_paren(operands[0], language)


# [L3] True When A Node Is A Ternary: A Conditional Expression That Is Not A GNU `?:` Fallback
def _is_ternary(node: TreeSitterNode, language: str) -> bool:
    return node.type in CONDITIONAL_NODES and not is_gnu_elvis(node, language)


# [L1] Per-Function Complexity For Every Function Of Every Block
def measure_file_functions(parsed: ParsedFile) -> list[FunctionMeasure]:
    rows: list[FunctionMeasure] = []
    for block in parsed.blocks:
        for entry in function_roots(block):
            cc, sloc, mass = measure_function_complexity(entry.node, block.source_bytes, block.spec)
            rows.append(
                FunctionMeasure(parsed.rel_posix_path, entry.name, entry.start_line, cc, sloc, mass)
            )
    return rows


# [L1] Nesting Finding Copy: The Depth, Its Band Bound, Then The Ordered Remedies
def _depth_message(name: str, depth: int, bound: str, *, remedies: str) -> str:
    return f"'{name}' has nesting depth {depth} ({bound}). {remedies}"


# [L2] Cognitive Complexity, Source Lines, And Mass (cognitive * sqrt(sloc)) For One Function
def measure_function_complexity(
    fn_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> tuple[int, int, float]:
    builder = _is_view_builder(fn_node, adapter_for(spec.name))
    cognitive = cognitive_complexity(fn_node, source_bytes, spec, result_builder=builder)
    sloc = max(1, (fn_node.end_point[0] - fn_node.start_point[0]) + 1)
    return cognitive, sloc, round(cognitive * math.sqrt(sloc), 2)


# [L1] Maximum Nesting Depth Under Root Nodes (Roots Sit At Depth 0, Nested Functions Are Skipped)
def _inspect_roots(
    roots: Sequence[TreeSitterNode], spec: LanguageSpec, *, flat_branches: bool
) -> int:
    max_depth = 0
    stack: list[tuple[TreeSitterNode, int]] = [(child, 0) for child in roots]
    while stack:
        node, depth = stack.pop()
        if node.type in spec.function_nodes:
            continue
        if zig_generic_function(node) is not None:
            continue
        next_depth = depth + 1 if _adds_depth(node, spec, flat_branches) else depth
        max_depth = max(max_depth, next_depth)
        stack.extend((child, next_depth) for child in node.named_children)
    return max_depth


# [L2] True When A Node Opens A Nesting Level (control node, not an else-if or a flat UI branch)
def _adds_depth(node: TreeSitterNode, spec: LanguageSpec, flat_branches: bool) -> bool:
    if node.type not in spec.control_nodes or _is_else_if(node):
        return False
    return not (flat_branches and node.type in VIEW_BUILDER_BRANCH_NODES)


# [L3] SwiftUI Result-Builder Scope: @ViewBuilder On The Unit's Declaration, Or A Computed `body`
# Property Typed `some View` Or `some Scene`. One leaf on purpose: the nesting and complexity call
# chains already reach call depth three here, so this function calls no other helper.
def _is_view_builder(fn_node: TreeSitterNode, adapter: LanguageAdapter) -> bool:
    is_property = fn_node.type == "computed_property"
    parent = fn_node.parent
    decl = parent if is_property and parent is not None else fn_node
    attrs = [child for child in decl.named_children if child.type == "attribute"]
    attrs += [
        attr
        for mod in decl.named_children
        if mod.type == "modifiers"
        for attr in mod.named_children
        if attr.type == "attribute"
    ]
    # Attribute name without its leading at-sign or argument list
    attr_names = {
        (attr.text or b"").decode("utf-8", errors="replace").lstrip("@").split("(")[0].strip()
        for attr in attrs
    }
    if attr_names & adapter.ui_builder_attrs:
        return True
    if not is_property or parent is None:
        return False
    name = parent.child_by_field_name("name")
    annotation = next(
        (child for child in parent.named_children if child.type == "type_annotation"), None
    )
    if name is None or annotation is None:
        return False
    name_text = (name.text or b"").decode("utf-8", errors="replace")
    annotation_text = (annotation.text or b"").decode("utf-8", errors="replace")
    return name_text == "body" and SOME_BUILDER_TYPE.fullmatch(annotation_text) is not None


# [L3] Strip Redundant Parentheses Around An Expression
def _unwrap_parens(node: TreeSitterNode, language: str) -> TreeSitterNode:
    while is_grouping_paren(node, language) and node.named_children:
        node = node.named_children[0]
    return node


# [L2] Every Function Root Of A Block For CANON-05 Measures: The Top And Member Functions, Then The
# Methods Of Types Declared Inside A Function Body (The Member Lists Stop At Function Bodies)
def function_roots(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    spec = block.spec
    scope_entries: dict[int, FunctionEntry] = {}
    stack = [(child, False) for child in block.root_node.named_children]
    while stack:
        node, in_function = stack.pop()
        if in_function and is_member_scope(node, spec.name):
            scope_entries.update(_scope_entries(node, block.source_bytes, spec))
        opens_body = in_function or _opens_function_body(node, spec)
        stack.extend((child, opens_body) for child in node.named_children)
    listed = (*block.top_functions, *block.member_functions)
    known = {entry.node.start_byte for entry in listed}
    return (*listed, *(entry for start, entry in scope_entries.items() if start not in known))


# [L3] True When A Node Is A Function Scope: A Function Declaration Or Body, Or A Closure Value
def _opens_function_body(node: TreeSitterNode, spec: LanguageSpec) -> bool:
    return node.type in spec.function_nodes or is_function_value(node, spec.name)


# [L3] Functions Declared Directly In A Member Scope, Or Held By Its Containers (A Zig Struct Keeps
# Its Functions As Direct Children), Keyed By Node Start
def _scope_entries(
    scope: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> dict[int, FunctionEntry]:
    entries = (
        *collect_member_functions(scope, source_bytes, spec),
        *collect_block_functions(scope.named_children, source_bytes, spec=spec),
    )
    return {entry.node.start_byte: entry for entry in entries}


# [L3] Node Hanging Off An if/else Parent Outside Its Consequence (Else-If Chain, Not Nesting)
def _is_else_if(node: TreeSitterNode) -> bool:
    parent = node.parent
    return (
        parent is not None
        and parent.type in ELSE_PARENTS
        and node != parent.child_by_field_name("consequence")
    )


# [L3] Build A Categorised CANON-05 Violation
def _flow(block: ParsedBlock, line: int, category: str, *, message: str) -> Violation:
    return Violation(block.file_path, line, "CANON-05", message, category=category)


BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    BlockRule(RuleSpec("CANON-05", "nesting-depth"), check_nesting_depth),
    BlockRule(RuleSpec("CANON-05", "nesting-max"), check_nesting_max),
    PlainBlockRule(RuleSpec("CANON-05", "nested-fn"), check_nested_fn),
    PlainBlockRule(RuleSpec("CANON-05", "nested-ternary"), check_nested_ternary),
)


# [L3] Measured Functions Above The Complexity Limit, Sorted By (Line, Name)
def select_hotspots(measures: Sequence[FunctionMeasure], limit: int) -> list[FunctionMeasure]:
    over_limit = (row for row in measures if row.cc > limit)
    return sorted(over_limit, key=lambda row: (row.line, row.name))
