"""CANON-05: control-flow shape (nesting, nested fns, nested ternaries) plus CC measurement."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.bands import band_for
from topdown.core.config import TopdownConfig
from topdown.core.ir.zig_nodes import zig_generic_function
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import (
    CcHotspot,
    ParsedBlock,
    ParsedFile,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.roles.nesting import (
    is_function_value,
    is_gnu_elvis,
    is_member_scope,
    is_nested_fn_decl,
)
from topdown.core.rules.canon01_size import (
    MODULE_UNIT_NAME,
    module_entry_statements,
    module_unit_lines,
    zig_test_entries,
)
from topdown.core.rules.rule_types import BlockRule, PlainBlockRule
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
SOME_BUILDER_TYPE = re.compile(r":\s*some\s+(?:\w+\.)*(?:View|Scene)\s*")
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
        for entry in (*block.top_functions, *block.member_functions)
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


# [L0] CANON-05/nested-ternary: Conditional Expression Directly Containing Another
def check_nested_ternary(block: ParsedBlock) -> RuleOutcome:
    found = [
        _flow(block, line, "nested-ternary", message=NESTED_TERNARY_MESSAGE)
        for line in _nested_ternary_lines(block.root_node, block.spec.name)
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


# [L1] Lines Of Named Function Declarations Under A Function Body. Inside A Member Scope (A Type Or
# Module Declared In The Body) A Named Function Is A Method: Not Flagged, But Its Body Is Searched.
def _nested_fn_lines(roots: Sequence[TreeSitterNode], spec: LanguageSpec) -> list[int]:
    lines: list[int] = []
    stack: list[tuple[TreeSitterNode, bool]] = [(node, False) for node in roots]
    while stack:
        node, in_member = stack.pop()
        if is_nested_fn_decl(node, spec.name) and not in_member:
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


# [L1] Line Of Every Ternary Conditional Expression That Contains Another Ternary
def _nested_ternary_lines(root: TreeSitterNode, language: str) -> list[int]:
    lines: list[int] = []
    stack: list[TreeSitterNode] = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if _is_ternary(node, language) and _has_conditional_child(node, language):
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


# [L2] True When Any Direct Operand (Parentheses Stripped) Is Itself A Ternary
def _has_conditional_child(node: TreeSitterNode, language: str) -> bool:
    return any(_is_ternary(_unwrap_parens(child), language) for child in node.named_children)


# [L3] True When A Node Is A Ternary: A Conditional Expression That Is Not A GNU `?:` Fallback
def _is_ternary(node: TreeSitterNode, language: str) -> bool:
    return node.type in CONDITIONAL_NODES and not is_gnu_elvis(node, language)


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


# [L2] True When A Unit Is A UI-Builder Scope: @ViewBuilder On It, Or SwiftUI `var body: some View`
def _is_view_builder(fn_node: TreeSitterNode, adapter: LanguageAdapter) -> bool:
    decl = _declaration_of(fn_node)
    if any(_attr_name(node) in adapter.ui_builder_attrs for node in _attribute_nodes(decl)):
        return True
    return _is_view_body(fn_node)


# [L3] The Node Holding A Computed Property's Attributes: Its property_declaration Or Subscript
def _declaration_of(fn_node: TreeSitterNode) -> TreeSitterNode:
    parent = fn_node.parent
    if fn_node.type == "computed_property" and parent is not None:
        return parent
    return fn_node


# [L3] SwiftUI Body Scope: A Computed Property Named body Whose Type Is some View Or some Scene
def _is_view_body(fn_node: TreeSitterNode) -> bool:
    decl = fn_node.parent
    if fn_node.type != "computed_property" or decl is None:
        return False
    name = decl.child_by_field_name("name")
    annotation = next(
        (child for child in decl.named_children if child.type == "type_annotation"), None
    )
    if name is None or annotation is None:
        return False
    name_text = (name.text or b"").decode("utf-8", errors="replace")
    annotation_text = (annotation.text or b"").decode("utf-8", errors="replace")
    return name_text == "body" and SOME_BUILDER_TYPE.fullmatch(annotation_text) is not None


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
