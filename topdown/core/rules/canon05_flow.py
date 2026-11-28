"""CANON-05: control-flow shape (nesting, nested fns, nested ternaries) plus CC measurement."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.bands import band_for
from topdown.core.config import TopdownConfig
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import (
    CcHotspot,
    ParsedBlock,
    ParsedFile,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.rules.rule_types import BlockRule
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

CC_BRANCH_NODES = frozenset(
    {
        "if_statement",
        "elif_clause",
        "ternary_expression",
        "conditional_expression",
        "if_expression",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "for_expression",
        "while_expression",
        "loop_expression",
        "except_clause",
        "catch_clause",
        "catch_block",
        "match_arm",
        "case_clause",
        "switch_case",
        "expression_case",
        "type_case",
        "switch_entry",
        "boolean_operator",
        "conjunction_expression",
        "disjunction_expression",
    }
)
SHORT_CIRCUIT_OPS = frozenset({b"&&", b"||"})
CONDITIONAL_NODES = frozenset({"conditional_expression", "ternary_expression"})
ELSE_PARENTS = frozenset({"else_clause", "elif_clause", "if_statement"})
VIEW_BUILDER_BRANCH_NODES = frozenset({"if_statement", "switch_statement"})
NESTED_TERNARY_MESSAGE = (
    "Nested ternary expression is banned -> replace with flat if/return guard clauses."
)
NESTING_WARN_REMEDIES = (
    "Try in order: (1) guard clause / early return, (2) lookup table or match, "
    "(3) split out one cohesive step of 6+ lines with a domain name."
)
NESTING_BLOCK_REMEDIES = (
    "Try in order: (1) guard clause / early return, (2) lookup table or match, "
    "(3) extract one cohesive step of 6+ lines with a domain name."
)


class FunctionMeasure(NamedTuple):
    """Cyclomatic complexity, source lines, and complexity mass for one function."""

    path: str
    name: str
    line: int
    cc: int
    sloc: int
    mass: float


# [L0] CANON-05/nesting-depth: Control Nesting Above The nesting_depth Target (Up To Its Max)
def check_nesting_depth(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    band = band_for(config.thresholds.bands, "nesting_depth", block.spec.name)
    adapter = adapter_for(block.spec.name)
    found: list[Violation] = []
    for entry in (*block.top_functions, *block.member_functions):
        depth, _ = inspect_function_body(entry.node, block.spec, adapter)
        if band.target < depth <= band.max:
            message = _depth_message(
                entry.name, depth, f"target {band.target}", remedies=NESTING_WARN_REMEDIES
            )
            found.append(_flow(block, entry.start_line, "nesting-depth", message=message))
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-05/nesting-max: Control Nesting Above The nesting_depth Max
def check_nesting_max(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    band = band_for(config.thresholds.bands, "nesting_depth", block.spec.name)
    adapter = adapter_for(block.spec.name)
    found: list[Violation] = []
    for entry in (*block.top_functions, *block.member_functions):
        depth, _ = inspect_function_body(entry.node, block.spec, adapter)
        if depth > band.max:
            message = _depth_message(
                entry.name, depth, f"cap {band.max}", remedies=NESTING_BLOCK_REMEDIES
            )
            found.append(_flow(block, entry.start_line, "nesting-max", message=message))
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-05/nested-fn: Function Declared Inside A Function
def check_nested_fn(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    message = "Nested function declaration inside a function is banned -> lift to module top level."
    adapter = adapter_for(block.spec.name)
    found = [
        _flow(block, line, "nested-fn", message=message)
        for entry in (*block.top_functions, *block.member_functions)
        for line in inspect_function_body(entry.node, block.spec, adapter)[1]
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-05/nested-ternary: Conditional Expression Directly Containing Another
def check_nested_ternary(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    found = [
        _flow(block, line, "nested-ternary", message=NESTED_TERNARY_MESSAGE)
        for line in _nested_ternary_lines(block.root_node)
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L0] Functions Whose Cyclomatic Complexity Exceeds max_complexity (Sorted By Line, Name)
def collect_cc_hotspots(parsed: ParsedFile, config: TopdownConfig) -> tuple[CcHotspot, ...]:
    limit = config.thresholds.max_complexity
    rows = select_hotspots(measure_file_functions(parsed), limit)
    return tuple(CcHotspot(row.path, row.name, row.line, row.cc) for row in rows)


# [L0] Total Complexity Mass (sum of cc * sqrt(sloc)) Of Every Function In The File
def complexity_mass(parsed: ParsedFile) -> float:
    return round(sum(row.mass for row in measure_file_functions(parsed)), 2)


# [L1] Line Of Every Conditional Expression That Contains Another Conditional
def _nested_ternary_lines(root: TreeSitterNode) -> list[int]:
    lines: list[int] = []
    stack: list[TreeSitterNode] = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type in CONDITIONAL_NODES and _has_conditional_child(node):
            lines.append(node.start_point[0] + 1)
    return sorted(lines)


# [L1] Per-Function Complexity For Every Function Of Every Block
def measure_file_functions(parsed: ParsedFile) -> list[FunctionMeasure]:
    rows: list[FunctionMeasure] = []
    for block in parsed.blocks:
        for entry in (*block.top_functions, *block.member_functions):
            cc, sloc, mass = measure_function_complexity(entry.node, block.source_bytes, block.spec)
            rows.append(
                FunctionMeasure(parsed.rel_posix_path, entry.name, entry.start_line, cc, sloc, mass)
            )
    return rows


# [L1] Nesting Finding Copy: The Depth, Its Band Bound, Then The Ordered Remedies
def _depth_message(name: str, depth: int, bound: str, *, remedies: str) -> str:
    return f"'{name}' has nesting depth {depth} ({bound}). {remedies}"


# [L2] True When Any Direct Operand (Parentheses Stripped) Is Itself A Conditional
def _has_conditional_child(node: TreeSitterNode) -> bool:
    return any(_unwrap_parens(child).type in CONDITIONAL_NODES for child in node.named_children)


# [L2] Cyclomatic Complexity, Source Lines, And Mass (cc * sqrt(sloc)) For One Function Node
def measure_function_complexity(
    fn_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> tuple[int, int, float]:
    cc = 1
    stack: list[TreeSitterNode] = list(reversed(fn_node.named_children))
    while stack:
        node = stack.pop()
        if node.type in spec.function_nodes:
            continue
        stack.extend(reversed(node.named_children))
        cc += 1 if _adds_branch(node, source_bytes) else 0
    sloc = max(1, (fn_node.end_point[0] - fn_node.start_point[0]) + 1)
    return cc, sloc, round(cc * math.sqrt(sloc), 2)


# [L1] Body Nesting Depth (else-if and UI-builder if/switch flat) And Nested Function Lines
def inspect_function_body(
    fn_node: TreeSitterNode, spec: LanguageSpec, adapter: LanguageAdapter
) -> tuple[int, list[int]]:
    max_depth = 0
    nested_lines: list[int] = []
    flat_branches = _is_view_builder(fn_node, adapter)
    stack: list[tuple[TreeSitterNode, int]] = [(child, 0) for child in fn_node.named_children]
    while stack:
        node, depth = stack.pop()
        if node.type in spec.function_nodes:
            nested_lines.append(node.start_point[0] + 1)
            continue
        next_depth = depth + 1 if _adds_depth(node, spec, flat_branches) else depth
        max_depth = max(max_depth, next_depth)
        stack.extend((child, next_depth) for child in node.named_children)
    return max_depth, sorted(nested_lines)


# [L2] True When A Function Has A UI-Builder Attribute (Swift @ViewBuilder): Its if/switch Are Flat
def _is_view_builder(fn_node: TreeSitterNode, adapter: LanguageAdapter) -> bool:
    return any(_attr_name(node) in adapter.ui_builder_attrs for node in _attribute_nodes(fn_node))


# [L2] True When A Node Opens A Nesting Level (control node, not an else-if or a flat UI branch)
def _adds_depth(node: TreeSitterNode, spec: LanguageSpec, flat_branches: bool) -> bool:
    if node.type not in spec.control_nodes or _is_else_if(node):
        return False
    return not (flat_branches and node.type in VIEW_BUILDER_BRANCH_NODES)


# [L3] Attribute Nodes On A Declaration: Direct Children, Or Children Of Its modifiers Node
def _attribute_nodes(fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    direct = [child for child in fn_node.named_children if child.type == "attribute"]
    modifiers = [child for child in fn_node.named_children if child.type == "modifiers"]
    nested = [attr for mod in modifiers for attr in mod.named_children if attr.type == "attribute"]
    return [*direct, *nested]


# [L3] Attribute Name Without Its Leading At-Sign Or Argument List
def _attr_name(node: TreeSitterNode) -> str:
    text = (node.text or b"").decode("utf-8", errors="replace")
    return text.lstrip("@").split("(")[0].strip()


# [L3] Strip Redundant Parentheses Around An Expression
def _unwrap_parens(node: TreeSitterNode) -> TreeSitterNode:
    while node.type == "parenthesized_expression" and node.named_children:
        node = node.named_children[0]
    return node


# [L3] Node Hanging Off An if/else Parent Outside Its Consequence (Else-If Chain, Not Nesting)
def _is_else_if(node: TreeSitterNode) -> bool:
    parent = node.parent
    return (
        parent is not None
        and parent.type in ELSE_PARENTS
        and node != parent.child_by_field_name("consequence")
    )


# [L3] True When A Node Is A Branch (if/elif, loop, handler, case, short-circuit operator)
def _adds_branch(node: TreeSitterNode, source_bytes: bytes) -> bool:
    if node.type in CC_BRANCH_NODES:
        return True
    operator = node.child_by_field_name("operator") if node.type == "binary_expression" else None
    if operator is None:
        return False
    return source_bytes[operator.start_byte : operator.end_byte] in SHORT_CIRCUIT_OPS


# [L3] Build A Categorised CANON-05 Violation
def _flow(block: ParsedBlock, line: int, category: str, *, message: str) -> Violation:
    return Violation(block.file_path, line, "CANON-05", message, category=category)


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(RuleSpec("CANON-05", "nesting-depth"), check_nesting_depth),
    BlockRule(RuleSpec("CANON-05", "nesting-max"), check_nesting_max),
    BlockRule(RuleSpec("CANON-05", "nested-fn"), check_nested_fn),
    BlockRule(RuleSpec("CANON-05", "nested-ternary"), check_nested_ternary),
)


# [L3] Measured Functions Above The Complexity Limit, Sorted By (Line, Name)
def select_hotspots(measures: Sequence[FunctionMeasure], limit: int) -> list[FunctionMeasure]:
    over_limit = (row for row in measures if row.cc > limit)
    return sorted(over_limit, key=lambda row: (row.line, row.name))
