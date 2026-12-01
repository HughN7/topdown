"""CANON-05 nesting depth walk: which nodes open a level, and the per-unit policy."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.ir.zig_nodes import zig_generic_function
from topdown.core.roles.nesting import (
    action_call_closure,
    builder_call_closure,
    framework_call_closure,
    is_depth_closure,
)
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

ELSE_PARENTS = frozenset({"else_clause", "elif_clause", "if_statement"})
VIEW_BUILDER_BRANCH_NODES = frozenset({"if_statement", "switch_statement"})


class DepthPolicy(NamedTuple):
    """What opens a nesting level: flat UI branches, closures, builder, framework and action names.

    `action_calls` only applies inside a view body (`flat_branches`): there an action closure
    counts its own nesting, because the builder's flat branches are for builder content only.
    """

    flat_branches: bool
    closures_add_depth: bool
    builder_calls: frozenset[str]
    framework_calls: frozenset[str]
    action_calls: frozenset[str] = frozenset()


# [L0] Maximum Nesting Depth Under Root Nodes (Roots Sit At Depth 0, Nested Functions Are Skipped,
# A Framework-Required Closure Restarts At Depth 0, A SwiftUI Action Closure Restarts And Counts)
def max_nesting_depth(
    roots: Sequence[TreeSitterNode], spec: LanguageSpec, policy: DepthPolicy
) -> int:
    max_depth = 0
    stack: list[tuple[TreeSitterNode, int, DepthPolicy]] = [(child, 0, policy) for child in roots]
    while stack:
        node, depth, scope = stack.pop()
        if node.type in spec.function_nodes:
            continue
        if zig_generic_function(node) is not None:
            continue
        if is_action_scope(node, spec, scope):
            stack.extend((child, 0, action_policy(scope)) for child in node.named_children)
            continue
        if is_framework_scope(node, spec, scope):
            stack.extend((child, 0, scope) for child in node.named_children)
            continue
        next_depth = depth + 1 if adds_depth(node, spec, scope) else depth
        max_depth = max(max_depth, next_depth)
        stack.extend((child, next_depth, scope) for child in node.named_children)
    return max_depth


# [L3] The Policy Inside A SwiftUI Action Closure: Its Ifs And Switches Count, And Its Closures
# Count As They Do In Plain Code (The Builder Exemptions Stop At The Action's Edge)
def action_policy(policy: DepthPolicy) -> DepthPolicy:
    return DepthPolicy(
        False, True, policy.builder_calls, policy.framework_calls, policy.action_calls
    )


# [L3] True When A Closure Is A SwiftUI Action Inside A View Body: it starts a fresh scope, and the
# nesting inside it counts normally (`Button { if .. }`, `.onTapGesture { }`, `Button(action: {})`)
def is_action_scope(node: TreeSitterNode, spec: LanguageSpec, policy: DepthPolicy) -> bool:
    return (
        policy.flat_branches
        and is_depth_closure(node, spec.name)
        and action_call_closure(node, policy.action_calls)
    )


# [L1] True When A Node Opens A Nesting Level: A control node (not an else-if or a flat UI branch),
# or a Swift/Rust closure outside a UI builder scope or builder call whose body holds nesting
def adds_depth(node: TreeSitterNode, spec: LanguageSpec, policy: DepthPolicy) -> bool:
    if is_depth_closure(node, spec.name):
        return (
            policy.closures_add_depth
            and not builder_call_closure(node, policy.builder_calls)
            and _holds_nesting(node, spec, policy)
        )
    if node.type not in spec.control_nodes or is_else_if(node):
        return False
    return not (policy.flat_branches and node.type in VIEW_BUILDER_BRANCH_NODES)


# [L3] Node Hanging Off An if/else Parent Outside Its Consequence (Else-If Chain, Not Nesting)
def is_else_if(node: TreeSitterNode) -> bool:
    parent = node.parent
    return (
        parent is not None
        and parent.type in ELSE_PARENTS
        and node != parent.child_by_field_name("consequence")
    )


# [L2] True When A Closure Body Holds A Control Node Or Another Closure (A One-Expression Leaf
# Closure such as `xs.filter { $0.ok }` adds no level). A framework closure inside it is a fresh
# scope, so it is skipped like a nested function
def _holds_nesting(closure: TreeSitterNode, spec: LanguageSpec, policy: DepthPolicy) -> bool:
    stack = list(closure.named_children)
    while stack:
        node = stack.pop()
        if node.type in spec.function_nodes or is_framework_scope(node, spec, policy):
            continue
        if is_depth_closure(node, spec.name):
            return True
        if node.type in spec.control_nodes:
            return True
        stack.extend(node.named_children)
    return False


# [L3] True When A Closure Is One A Framework Requires (Swift `Task`, GPUI `cx.spawn`): its body
# is a fresh nesting scope, so it adds no level to the enclosing code
def is_framework_scope(node: TreeSitterNode, spec: LanguageSpec, policy: DepthPolicy) -> bool:
    return is_depth_closure(node, spec.name) and framework_call_closure(
        node, policy.framework_calls
    )
