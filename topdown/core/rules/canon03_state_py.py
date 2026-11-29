"""Python lifecycle-boolean detection for CANON-03/state-candidate (functions and classes)."""

from __future__ import annotations

import re
from typing import NamedTuple

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

LIFECYCLE_NAME = re.compile(
    r"^(?:(?:is|has|was)_(?:loading|pending|fetching|submitting|saving|retrying|error|errored"
    r"|failed|rejected|success|succeeded|loaded|ready|done|completed|idle)"
    r"|(?:loading|pending|fetching|submitting|errored|failed|succeeded))$"
)
NON_BOOL_CONSTANTS = frozenset(
    {"integer", "float", "string", "concatenated_string", "none", "ellipsis"}
)
BOOL_LITERALS = frozenset({"true", "false"})
FUNCTION_STOPS = frozenset({"function_definition", "class_definition"})
PARAM_TYPES = frozenset(
    {"identifier", "typed_parameter", "default_parameter", "typed_default_parameter"}
)


class Candidate(NamedTuple):
    """One declared name with its optional annotation and assigned value."""

    name: str
    line: int
    annotation: TreeSitterNode | None
    value: TreeSitterNode | None


# [L0] Ordered Unique Lifecycle Boolean Names Owned By A Python Function
def function_flags(block: ParsedBlock, fn_node: TreeSitterNode) -> list[str]:
    params = fn_node.child_by_field_name("parameters")
    found = [] if params is None else [_param(block, kid) for kid in params.named_children]
    candidates = [cand for cand in found if cand is not None]
    candidates.extend(_assignments(block, fn_node, stop_at=FUNCTION_STOPS, attrs=False))
    return _matched(block, candidates)


# [L0] Ordered Unique Lifecycle Boolean Names Owned By A Python Class
def class_flags(block: ParsedBlock, class_node: TreeSitterNode) -> list[str]:
    body = class_node.child_by_field_name("body")
    direct: list[Candidate] = []
    if body is not None:
        for stmt in body.named_children:
            direct.extend(_class_body_assignment(block, stmt))
    owned = _assignments(block, class_node, stop_at=frozenset({"class_definition"}), attrs=True)
    return _matched(block, [*direct, *owned])


# [L1] Candidates That Pass The Lifecycle-Name And Boolean Tests, De-duplicated In Order
def _matched(block: ParsedBlock, candidates: list[Candidate]) -> list[str]:
    ordered = sorted(candidates, key=lambda cand: cand.line)
    names = [cand.name for cand in ordered if _is_lifecycle_bool(block, cand)]
    return list(dict.fromkeys(names))


# [L2] Candidate For One Python parameter child (splats and separators yield None)
def _param(block: ParsedBlock, child: TreeSitterNode) -> Candidate | None:
    if child.type not in PARAM_TYPES:
        return None
    ident = child if child.type == "identifier" else _first_identifier(child)
    if ident is None:
        return None
    return Candidate(
        text_of(block, ident),
        ident.start_point[0] + 1,
        child.child_by_field_name("type"),
        child.child_by_field_name("value"),
    )


# [L2] `name: bool = ...` / `name = ...` statements sitting directly in a class body
def _class_body_assignment(block: ParsedBlock, stmt: TreeSitterNode) -> list[Candidate]:
    node = stmt.named_children[0] if stmt.type == "expression_statement" else None
    if node is None or node.type != "assignment":
        return []
    left = node.child_by_field_name("left")
    if left is None or left.type != "identifier":
        return []
    return [_assignment_candidate(block, node, left)]


# [L2] Assignment Candidates Reachable Without Crossing A Nested Scope Boundary
def _assignments(
    block: ParsedBlock, scope: TreeSitterNode, *, stop_at: frozenset[str], attrs: bool
) -> list[Candidate]:
    found: list[Candidate] = []
    stack = list(reversed(scope.named_children))
    while stack:
        node = stack.pop()
        if node.type in stop_at:
            continue
        stack.extend(reversed(node.named_children))
        target = _assignment_target(block, node, attrs=attrs)
        if target is not None:
            found.append(_assignment_candidate(block, node, target))
    return found


# [L3] Name Matches A Lifecycle Pattern And The Declaration Looks Boolean
def _is_lifecycle_bool(block: ParsedBlock, cand: Candidate) -> bool:
    if LIFECYCLE_NAME.match(cand.name) is None:
        return False
    if cand.annotation is not None:
        return text_of(block, cand.annotation).strip("\"' ") == "bool"
    value_type = None if cand.value is None else cand.value.type
    if value_type in BOOL_LITERALS:
        return True
    prefixed = cand.name.startswith(("is_", "has_", "was_"))
    return prefixed and (cand.value is None or value_type not in NON_BOOL_CONSTANTS)


# [L3] First Identifier Child Of A Typed Or Defaulted Parameter
def _first_identifier(child: TreeSitterNode) -> TreeSitterNode | None:
    named = child.child_by_field_name("name")
    if named is not None and named.type == "identifier":
        return named
    return next((kid for kid in child.named_children if kid.type == "identifier"), None)


# [L3] Candidate For One assignment node whose target has already been resolved
def _assignment_candidate(
    block: ParsedBlock, node: TreeSitterNode, target: TreeSitterNode
) -> Candidate:
    return Candidate(
        text_of(block, target),
        node.start_point[0] + 1,
        node.child_by_field_name("type"),
        node.child_by_field_name("right"),
    )


# [L3] Name node an assignment writes to (plain name, or `self.attr` for classes)
def _assignment_target(
    block: ParsedBlock, node: TreeSitterNode, *, attrs: bool
) -> TreeSitterNode | None:
    if node.type != "assignment":
        return None
    left = node.child_by_field_name("left")
    if left is None:
        return None
    if not attrs:
        return left if left.type == "identifier" else None
    obj = left.child_by_field_name("object") if left.type == "attribute" else None
    attr = left.child_by_field_name("attribute") if obj is not None else None
    is_self = obj is not None and text_of(block, obj) == "self"
    return attr if is_self else None
