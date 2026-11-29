"""CANON-05/complexity roles: cognitive-complexity constructs defined once, language-neutral.

Each construct is a Role. Per-language node names are the only data here; a language missing a
role has no nodes in it. The scorer asks `role_of(language, node_type)` and never branches on a
language. TypeScript, TSX, JavaScript and Svelte scripts share one grammar family and one table.

- BRANCH: an `if` (+1, plus nesting). ELSE_IF and ELSE: +1 flat, no nesting increment.
- TERNARY: a conditional expression (+1, plus nesting). SWITCH: a whole switch or match counts
  once; its arms, default arms and stacked labels cost nothing.
- LOOP and CATCH: +1, plus nesting. JUMP: a goto always counts +1; LABELED_JUMP only when it names
  a label (see LABEL_NODES).
- BOOL_OP: +1 per run of one short-circuit operator (BOOL_OPERATORS filters the node type).
- NESTING_SCOPE: costs nothing but deepens nesting for its contents (closures, lambdas). A trailing
  closure in a result-builder scope is the exception: no nesting (see is_trailing_closure).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from types import MappingProxyType

from topdown.core.ts_node import TreeSitterNode


class Role(Enum):
    BRANCH = "branch"
    ELSE_IF = "else-if"
    ELSE = "else"
    TERNARY = "ternary"
    SWITCH = "switch"
    LOOP = "loop"
    CATCH = "catch"
    JUMP = "jump"
    LABELED_JUMP = "labeled-jump"
    BOOL_OP = "bool-op"
    NESTING_SCOPE = "nesting-scope"


_Table = Mapping[Role, frozenset[str]]
_C_LIKE_OPERATORS: Mapping[str, frozenset[bytes]] = MappingProxyType(
    {"binary_expression": frozenset({b"&&", b"||"})}
)
_ANY_OPERATOR: frozenset[bytes] = frozenset()

_JS_ROLES: _Table = {
    Role.BRANCH: frozenset({"if_statement"}),
    Role.ELSE: frozenset({"else_clause"}),
    Role.TERNARY: frozenset({"ternary_expression"}),
    Role.SWITCH: frozenset({"switch_statement"}),
    Role.LOOP: frozenset({"for_statement", "for_in_statement", "while_statement", "do_statement"}),
    Role.CATCH: frozenset({"catch_clause"}),
    Role.LABELED_JUMP: frozenset({"break_statement", "continue_statement"}),
    Role.BOOL_OP: frozenset({"binary_expression"}),
    Role.NESTING_SCOPE: frozenset({"arrow_function", "function_expression"}),
}

COMPLEXITY_ROLES: Mapping[str, _Table] = MappingProxyType(
    {
        "python": {
            Role.BRANCH: frozenset({"if_statement"}),
            Role.ELSE_IF: frozenset({"elif_clause"}),
            Role.ELSE: frozenset({"else_clause"}),
            Role.TERNARY: frozenset({"conditional_expression"}),
            Role.SWITCH: frozenset({"match_statement"}),
            Role.LOOP: frozenset({"for_statement", "while_statement"}),
            Role.CATCH: frozenset({"except_clause", "except_group_clause"}),
            Role.BOOL_OP: frozenset({"boolean_operator"}),
            Role.NESTING_SCOPE: frozenset({"lambda"}),
        },
        "typescript": _JS_ROLES,
        "tsx": _JS_ROLES,
        "javascript": _JS_ROLES,
        "rust": {
            Role.BRANCH: frozenset({"if_expression"}),
            Role.ELSE: frozenset({"else_clause"}),
            Role.SWITCH: frozenset({"match_expression"}),
            Role.LOOP: frozenset({"for_expression", "while_expression", "loop_expression"}),
            Role.LABELED_JUMP: frozenset({"break_expression", "continue_expression"}),
            Role.BOOL_OP: frozenset({"binary_expression"}),
            Role.NESTING_SCOPE: frozenset({"closure_expression"}),
        },
        # Swift `else` is an anonymous token; `do_statement` is a plain block, not a loop
        "swift": {
            Role.BRANCH: frozenset({"if_statement"}),
            Role.TERNARY: frozenset({"ternary_expression"}),
            Role.SWITCH: frozenset({"switch_statement"}),
            Role.LOOP: frozenset({"for_statement", "while_statement", "repeat_while_statement"}),
            Role.CATCH: frozenset({"catch_block"}),
            Role.LABELED_JUMP: frozenset({"control_transfer_statement"}),
            Role.BOOL_OP: frozenset({"conjunction_expression", "disjunction_expression"}),
            Role.NESTING_SCOPE: frozenset({"lambda_literal"}),
        },
        # Go `else` has no node: the `alternative` field holds an `if` (else-if) or a block (else)
        "go": {
            Role.BRANCH: frozenset({"if_statement"}),
            Role.SWITCH: frozenset(
                {"expression_switch_statement", "type_switch_statement", "select_statement"}
            ),
            Role.LOOP: frozenset({"for_statement"}),
            Role.JUMP: frozenset({"goto_statement"}),
            Role.LABELED_JUMP: frozenset({"break_statement", "continue_statement"}),
            Role.BOOL_OP: frozenset({"binary_expression"}),
            Role.NESTING_SCOPE: frozenset({"func_literal"}),
        },
        "c": {
            Role.BRANCH: frozenset({"if_statement"}),
            Role.ELSE: frozenset({"else_clause"}),
            Role.TERNARY: frozenset({"conditional_expression"}),
            Role.SWITCH: frozenset({"switch_statement"}),
            Role.LOOP: frozenset({"for_statement", "while_statement", "do_statement"}),
            Role.JUMP: frozenset({"goto_statement"}),
            Role.BOOL_OP: frozenset({"binary_expression"}),
        },
        # Zig `catch`/`try`/`orelse` are error propagation and cost nothing
        "zig": {
            Role.BRANCH: frozenset({"if_statement", "if_expression"}),
            Role.ELSE: frozenset({"else_clause"}),
            Role.SWITCH: frozenset({"switch_expression"}),
            Role.LOOP: frozenset(
                {"for_statement", "while_statement", "for_expression", "while_expression"}
            ),
            Role.LABELED_JUMP: frozenset({"break_expression", "continue_expression"}),
            Role.BOOL_OP: frozenset({"binary_expression"}),
        },
    }
)

# BOOL_OP node type -> operator spellings that count; an empty set means every node of that type
BOOL_OPERATORS: Mapping[str, Mapping[str, frozenset[bytes]]] = MappingProxyType(
    {
        "python": {"boolean_operator": _ANY_OPERATOR},
        "typescript": _C_LIKE_OPERATORS,
        "tsx": _C_LIKE_OPERATORS,
        "javascript": _C_LIKE_OPERATORS,
        "rust": _C_LIKE_OPERATORS,
        "swift": {"conjunction_expression": _ANY_OPERATOR, "disjunction_expression": _ANY_OPERATOR},
        "go": _C_LIKE_OPERATORS,
        "c": _C_LIKE_OPERATORS,
        "zig": {"binary_expression": frozenset({b"and", b"or"})},
    }
)

# Child node types that make a break/continue a labeled jump (a goto-like break in linear flow)
LABEL_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "typescript": frozenset({"statement_identifier"}),
        "tsx": frozenset({"statement_identifier"}),
        "javascript": frozenset({"statement_identifier"}),
        "rust": frozenset({"label"}),
        "swift": frozenset({"simple_identifier"}),
        "go": frozenset({"label_name"}),
        "zig": frozenset({"break_label"}),
    }
)

# Node types that hold a trailing closure: the closure follows a call's arguments (`VStack { ... }`,
# `ForEach(xs) { x in ... }`). A labeled argument closure (`perform: { ... }`) sits under its
# value_argument instead and is not a trailing closure.
TRAILING_CLOSURE_HOLDERS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"swift": frozenset({"call_suffix"})}
)


def _role_by_node_type(table: _Table) -> dict[str, Role]:
    by_type: dict[str, Role] = {}
    for role, types in table.items():
        for node_type in types:
            by_type[node_type] = role
    return by_type


_ROLE_BY_TYPE: Mapping[str, Mapping[str, Role]] = MappingProxyType(
    {language: _role_by_node_type(table) for language, table in COMPLEXITY_ROLES.items()}
)


# [L3] Role Of A Node Type In A Language, Or None When The Type Costs Nothing
def role_of(language: str, node_type: str) -> Role | None:
    return _ROLE_BY_TYPE.get(language, {}).get(node_type)


# [L3] Role Test: A Closure Passed As A Trailing Argument (Its Parent Holds The Call's Suffix)
def is_trailing_closure(node: TreeSitterNode, language: str) -> bool:
    parent = node.parent
    return parent is not None and parent.type in TRAILING_CLOSURE_HOLDERS.get(language, frozenset())
