"""CANON-05/complexity measure: cognitive complexity of one function (Sonar style).

Roles come from `topdown.core.roles.complexity`. Cost: +1 per break in linear flow (if, else-if,
else, ternary, a switch as a whole, loops, catch, goto and labeled jumps), plus the nesting level
for the nested ones, plus 1 per run of one boolean operator. Recursion is not counted. Nested
named functions are skipped (they are measured as functions of their own); closures and lambdas
count inline and deepen nesting, except a trailing closure inside a result-builder scope (a SwiftUI
`body`, a @ViewBuilder unit): that closure adds no nesting, and its branches still cost +1.
"""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.roles.complexity import (
    BOOL_OPERATORS,
    LABEL_NODES,
    Role,
    is_trailing_closure,
    role_of,
)
from topdown.core.roles.nesting import is_gnu_elvis
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

NESTING_ROLES = frozenset(
    {Role.BRANCH, Role.TERNARY, Role.SWITCH, Role.LOOP, Role.CATCH, Role.NESTING_SCOPE}
)
IF_ROLES = frozenset({Role.BRANCH, Role.ELSE_IF})
ELSE_ROLES = frozenset({Role.ELSE, Role.ELSE_IF})
PAREN_NODES = frozenset({"parenthesized_expression"})
JUMP_KEYWORDS = frozenset({"break", "continue"})


class _Visit(NamedTuple):
    """One node to score: the nesting level it sits at, and whether it continues an if chain."""

    node: TreeSitterNode
    nest: int
    chained: bool


class _Step(NamedTuple):
    """The cost one node adds and the nodes it sends on, each with its nesting level."""

    cost: int
    onward: list[_Visit]


# [L0] Cognitive Complexity Of One Function Node (Nested Named Functions Are Skipped). In A
# Result-Builder Scope (Its Caller Says So) A Trailing Closure Adds No Nesting.
def cognitive_complexity(
    fn_node: TreeSitterNode,
    source_bytes: bytes,
    spec: LanguageSpec,
    *,
    result_builder: bool = False,
) -> int:
    total = 0
    stack = [_Visit(child, 0, False) for child in reversed(fn_node.named_children)]
    while stack:
        visit = stack.pop()
        if visit.node.type in spec.function_nodes:
            continue
        step = _score(visit, source_bytes, spec.name, result_builder)
        total += step.cost
        stack.extend(reversed(step.onward))
    return total


# [L1] Cost And Onward Visits For One Node, Chosen By Its Role
def _score(visit: _Visit, source_bytes: bytes, language: str, result_builder: bool) -> _Step:
    node = visit.node
    role = _effective_role(node, language)
    if role in IF_ROLES:
        return _if_step(visit, language)
    if role is Role.NESTING_SCOPE and result_builder and is_trailing_closure(node, language):
        return _Step(0, _same_level(node, visit.nest))
    if role in NESTING_ROLES:
        cost = 0 if role is Role.NESTING_SCOPE else 1 + visit.nest
        return _Step(cost, _deeper(node, visit.nest))
    if role is Role.BOOL_OP:
        return _Step(_bool_cost(node, source_bytes, language), _same_level(node, visit.nest))
    if role is Role.JUMP or (role is Role.LABELED_JUMP and _names_label(node, language)):
        return _Step(1, _same_level(node, visit.nest))
    return _Step(0, _same_level(node, visit.nest))


# [L2] An if / else-if: cost 1 (plus nesting unless it continues a chain); else parts cost 1 flat
def _if_step(visit: _Visit, language: str) -> _Step:
    node = visit.node
    flat = visit.chained or role_of(language, node.type) is Role.ELSE_IF
    cost = 1 if flat else 1 + visit.nest
    onward: list[_Visit] = []
    after_else = False
    for child in node.children:
        if child.type == "else":
            after_else = True
        elif child.is_named:
            step = _if_child(node, child, after_else=after_else, nest=visit.nest, language=language)
            cost += step.cost
            onward.extend(step.onward)
            after_else = False
    return _Step(cost, onward)


# [L2] 1 For A Boolean Operator Node That Opens A Run, 0 For A Continuation Of The Same Operator
def _bool_cost(node: TreeSitterNode, source_bytes: bytes, language: str) -> int:
    operator = _operator_key(node, source_bytes)
    allowed = BOOL_OPERATORS.get(language, {}).get(node.type)
    if allowed is None or (allowed and operator not in allowed):
        return 0
    parent = node.parent
    while parent is not None and parent.type in PAREN_NODES:
        parent = parent.parent
    if parent is not None and parent.type == node.type:
        return 0 if _operator_key(parent, source_bytes) == operator else 1
    return 1


# [L3] Role Of A Node: A GNU `a ?: b` Fallback Is Not A Ternary
def _effective_role(node: TreeSitterNode, language: str) -> Role | None:
    role = role_of(language, node.type)
    if role is Role.TERNARY and is_gnu_elvis(node, language):
        return None
    return role


# [L3] One Child Of An if: its cost and visits. Condition and body sit one level deeper; an else-if
# (an if reached as an else part, wrapped or not) continues the chain at this level for no
# nesting; a plain else body costs 1 flat and its contents sit one level deeper.
def _if_child(
    parent: TreeSitterNode, child: TreeSitterNode, *, after_else: bool, nest: int, language: str
) -> _Step:
    role = role_of(language, child.type)
    alternative = parent.child_by_field_name("alternative")
    if not (after_else or role in ELSE_ROLES or alternative == child):
        return _Step(0, [_Visit(child, nest + 1, False)])
    if role in IF_ROLES:
        return _Step(0, [_Visit(child, nest, True)])
    inner = list(child.named_children) if role is Role.ELSE else [child]
    if role is Role.ELSE and len(inner) == 1 and role_of(language, inner[0].type) is Role.BRANCH:
        return _Step(0, [_Visit(inner[0], nest, True)])
    return _Step(1, [_Visit(node, nest + 1, False) for node in inner])


# [L3] Every Named Child One Nesting Level Deeper
def _deeper(node: TreeSitterNode, nest: int) -> list[_Visit]:
    return [_Visit(child, nest + 1, False) for child in node.named_children]


# [L3] Every Named Child At The Same Nesting Level
def _same_level(node: TreeSitterNode, nest: int) -> list[_Visit]:
    return [_Visit(child, nest, False) for child in node.named_children]


# [L3] A break/continue that names a label (its first token is the keyword, a label node follows)
def _names_label(node: TreeSitterNode, language: str) -> bool:
    first = node.children[0].type if node.children else ""
    labels = LABEL_NODES.get(language, frozenset())
    return first in JUMP_KEYWORDS and any(child.type in labels for child in node.named_children)


# [L3] Operator Spelling Of A Boolean Node, Or Its Node Type When It Carries No Operator Field
def _operator_key(node: TreeSitterNode, source_bytes: bytes) -> bytes:
    operator = node.child_by_field_name("operator")
    if operator is None:
        return node.type.encode()
    return source_bytes[operator.start_byte : operator.end_byte]
