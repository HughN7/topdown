"""CANON-05/recursion: direct or mutual recursion with no depth or limit parameter read by the call.

A recursive call re-enters the function itself, or, inside a mutual cycle, one of its strongly
connected component's members; a method re-enters itself through `self.f(...)` and its per-language
spellings. A depth or limit parameter (roles/recursion.py) silences the function only when the bound
is enforced: a recursive call computes with it (`depth - 1`) or the function compares it
(`depth <= 0`). A bare pass-through stays flagged. Test files and test items are exempt.
"""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import FnKey, FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.roles.recursion import (
    BINARY_NODES,
    arithmetic_names,
    compared_names,
    declared_names,
    is_depth_name,
    is_self_call,
)
from topdown.core.rules.canon01_layout import mutual_recursion_groups
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

MESSAGE = (
    "recursion: prefer a loop with an explicit stack; a depth/limit parameter documents the bound"
)


# [L0] CANON-05/recursion: Direct Or Mutual Recursion With No Depth Or Limit Parameter Passed On
def check_recursion(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if is_test_path(block.file_path, config):
        return RuleOutcome((), frozenset())
    groups = mutual_recursion_groups(block)
    found: list[Violation] = []
    for entry in (*block.top_functions, *block.member_functions):
        if is_test_item(block, entry) or entry.node.has_error:  # partial tree: a fake body
            continue
        calls = _recursive_calls(block, entry, groups)
        if calls and not _bounded_by_parameter(block, entry, calls):
            found.append(
                Violation(block.file_path, entry.start_line, "CANON-05", MESSAGE, "recursion")
            )
    return RuleOutcome(tuple(found), frozenset())


# [L2] Calls In The Body That Re-enter This Function: Itself, Or A Member Of Its Cycle
def _recursive_calls(
    block: ParsedBlock, entry: FunctionEntry, groups: tuple[frozenset[FnKey], ...]
) -> list[TreeSitterNode]:
    language = block.spec.name
    is_member = entry in block.member_functions
    if is_member and sum(1 for other in block.member_functions if other.name == entry.name) > 1:
        return []
    names: set[str] = set()
    if not is_member:
        key: FnKey = (entry.name, entry.start_line)
        cycle = next((group for group in groups if key in group), frozenset())
        names = {entry.name} | {name for name, _line in cycle}
    return [
        call
        for call in _body_calls(block, entry.node)
        if _callee_name(language, call) in names
        or (is_member and is_self_call(language, _callee_name(language, call), entry.name))
    ]


# [L2] Whether A Depth Or Limit Parameter Is Computed With In A Recursive Call Or Compared
def _bounded_by_parameter(
    block: ParsedBlock, entry: FunctionEntry, calls: list[TreeSitterNode]
) -> bool:
    language = block.spec.name
    depth_names = _depth_parameters(language, entry.node)
    if not depth_names:
        return False
    if any(depth_names & arithmetic_names(language, call) for call in calls):
        return True
    body = entry.node.child_by_field_name("body")
    return body is not None and bool(depth_names & compared_names(language, body))


# [L3] Depth Or Limit Parameter Names A Function Declares
def _depth_parameters(language: str, fn_node: TreeSitterNode) -> set[str]:
    depth_names: set[str] = set()
    for param in parameter_nodes(fn_node):
        depth_names.update(name for name in declared_names(language, param) if is_depth_name(name))
    return depth_names


# [L3] Call Nodes Anywhere In One Function's Body, Nested Calls Included
def _body_calls(block: ParsedBlock, fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    body = fn_node.child_by_field_name("body")
    stack = [] if body is None else [body]
    calls: list[TreeSitterNode] = []
    while stack:
        node = stack.pop()
        if node.type in block.spec.call_nodes:
            calls.append(node)
        stack.extend(node.named_children)
    return calls


# [L3] Callee Text Of One Call (The `function` Field, Else The First Named Child)
def _callee_name(language: str, call: TreeSitterNode) -> str:
    callee = call.child_by_field_name("function") or next(iter(call.named_children), None)
    # tree-sitter-swift puts the call suffix on a whole `a * f` chain; the callee is its tail
    operators = BINARY_NODES.get(language, frozenset()) | {"prefix_expression"}
    while callee is not None and language == "swift" and callee.type in operators:
        callee = callee.named_children[-1] if callee.named_children else None
    return "" if callee is None else (callee.text or b"").decode("utf-8", errors="replace")


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(RuleSpec("CANON-05", "recursion"), check_recursion),
)
