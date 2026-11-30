"""Roles of CANON-05/recursion: identifier leaves, binders, depth names, operators, self calls.

Per-language spellings are data here; the rule module reads them through the helpers below. Every
table is keyed by language, so `tests/unit/test_roles_completeness.py` requires each other supported
language to be listed there with a reason; all nine supported languages are filled in here.
"""

from __future__ import annotations

import re

from topdown.core.ts_node import TreeSitterNode

# Role DEPTH_PARAM_NAMES: a parameter name that documents a recursion bound. `max_*` is a bound too.
DEPTH_PARAM_NAMES: frozenset[str] = frozenset(
    {"max_depth", "depth", "limit", "budget", "remaining", "level"}
)
DEPTH_PARAM_PREFIX = "max_"

# Role SWIFT_OPERATOR_NODES: swift operator expressions. tree-sitter-swift hangs a call suffix on a
# whole operand chain (`a + f(x)` is a call of `a + f`), so the real callee is the chain tail.
SWIFT_OPERATOR_NODES: frozenset[str] = frozenset(
    {
        "additive_expression",
        "multiplicative_expression",
        "infix_expression",
        "nil_coalescing_expression",
        "comparison_expression",
        "equality_expression",
        "conjunction_expression",
        "disjunction_expression",
        "range_expression",
        "prefix_expression",
        "ternary_expression",
    }
)


# [L2] Real Callee Of A Swift Call: Descend Operator Operand Chains To Their Last Operand
def swift_tail_callee(callee: TreeSitterNode | None) -> TreeSitterNode | None:
    while callee is not None and callee.type in SWIFT_OPERATOR_NODES:
        operation = callee.child_by_field_name("operation")
        if callee.type == "prefix_expression" and operation is not None and operation.type == ".":
            return None  # an implicit member (`.init(...)`) names no callee, so never a self-call
        callee = callee.named_children[-1] if callee.named_children else None
    return callee


# Role BINARY_NODES: node types of a two-operand expression; the operator is a direct child.
BINARY_NODES: dict[str, frozenset[str]] = {
    "python": frozenset({"binary_operator", "comparison_operator"}),
    "typescript": frozenset({"binary_expression"}),
    "tsx": frozenset({"binary_expression"}),
    "javascript": frozenset({"binary_expression"}),
    "rust": frozenset({"binary_expression"}),
    "swift": SWIFT_OPERATOR_NODES,
    "go": frozenset({"binary_expression"}),
    "c": frozenset({"binary_expression"}),
    "zig": frozenset({"binary_expression"}),
}

# Role ARITHMETIC_OPERATORS / COMPARISON_OPERATORS: operator spellings shared by all languages.
# A depth name is enforced when a recursive call computes with it or the function compares it.
ARITHMETIC_OPERATORS: frozenset[str] = frozenset({"+", "-", "*", "/", "//", "%"})
COMPARISON_OPERATORS: frozenset[str] = frozenset({"<", "<=", ">", ">=", "==", "!="})

# Role SELF_CALL_PREFIXES: callee spellings that re-enter a method of the enclosing type.
SELF_CALL_PREFIXES: dict[str, tuple[str, ...]] = {
    "python": ("self.", "cls."),
    "typescript": ("this.",),
    "tsx": ("this.",),
    "javascript": ("this.",),
    "rust": ("self.", "Self::"),
    "swift": ("self.", "Self."),
    "go": (),  # the receiver has a free name; go methods are not matched
    "c": (),  # no methods
    "zig": (),  # no implicit self spelling
}

# Role BARE_CALL_IS_METHOD: whether `f(...)` inside a method resolves to that type's method `f`.
BARE_CALL_IS_METHOD: dict[str, bool] = {
    "python": False,  # a bare name is the module-level function
    "typescript": False,
    "tsx": False,
    "javascript": False,
    "rust": False,  # methods need `self.` or `Self::`
    "swift": True,
    "go": False,
    "c": False,
    "zig": False,
}

# Role IDENTIFIER_NODES: leaf node types that spell a variable name, as a read or as a binder.
_JS_IDENTIFIERS = frozenset(
    {"identifier", "shorthand_property_identifier", "shorthand_property_identifier_pattern"}
)
IDENTIFIER_NODES: dict[str, frozenset[str]] = {
    "python": frozenset({"identifier"}),
    "typescript": _JS_IDENTIFIERS,
    "tsx": _JS_IDENTIFIERS,
    "javascript": _JS_IDENTIFIERS,
    "rust": frozenset({"identifier"}),
    "swift": frozenset({"simple_identifier"}),
    "go": frozenset({"identifier"}),
    "c": frozenset({"identifier"}),
    "zig": frozenset({"identifier"}),
}

# Role PARAMETER_NAME_FIELDS: the fields of a parameter node that hold its binder. The type sits in
# another field, so only these children are read for the name. Python `typed_parameter` and `*args`
# have no field; their binder is the first identifier child (see `declared_names`).
PARAMETER_NAME_FIELDS: dict[str, frozenset[str]] = {
    "python": frozenset({"name"}),
    "typescript": frozenset({"pattern"}),
    "tsx": frozenset({"pattern"}),
    "javascript": frozenset({"pattern"}),
    "rust": frozenset({"pattern"}),
    "swift": frozenset({"name"}),
    "go": frozenset({"name"}),
    "c": frozenset({"declarator"}),
    "zig": frozenset({"name"}),
}

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


# [L1] Whether A Parameter Name Documents A Recursion Bound (camelCase names count as snake_case)
def is_depth_name(name: str) -> bool:
    snake = _CAMEL_BOUNDARY.sub("_", name).lower()
    return snake in DEPTH_PARAM_NAMES or snake.startswith(DEPTH_PARAM_PREFIX)


# [L1] Binder Names One Parameter Declares (Its Name Fields, Else Its First Identifier Child)
def declared_names(language: str, param: TreeSitterNode) -> list[str]:
    identifiers = IDENTIFIER_NODES.get(language, frozenset())
    if param.type in identifiers:
        return [_text(param)]
    binders = _binder_children(language, param)
    names = (_first_identifier(binder, identifiers) for binder in binders)
    return [name for name in names if name is not None]


# [L2] Children Of A Parameter That Hold Its Binder (Named Fields, Or The First Identifier Child)
def _binder_children(language: str, param: TreeSitterNode) -> list[TreeSitterNode]:
    fields = PARAMETER_NAME_FIELDS.get(language, frozenset())
    named = [
        kid for idx, kid in enumerate(param.children) if param.field_name_for_child(idx) in fields
    ]
    if named:
        return named
    identifiers = IDENTIFIER_NODES.get(language, frozenset())
    first = next((kid for kid in param.named_children if kid.type in identifiers), None)
    return [] if first is None else [first]


# [L2] Pre-Order First Identifier Leaf Under A Node, Or None
def _first_identifier(node: TreeSitterNode, identifiers: frozenset[str]) -> str | None:
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type in identifiers:
            return _text(current)
        stack.extend(reversed(current.named_children))
    return None


# [L1] Whether A Callee Spelling Is This Method Called Through Its Own Type
def is_self_call(language: str, callee: str, name: str) -> bool:
    prefixes = SELF_CALL_PREFIXES.get(language, ())
    bare = BARE_CALL_IS_METHOD.get(language, False)
    return (bare and callee == name) or any(callee == prefix + name for prefix in prefixes)


# [L0] Names Used As Operands Of Arithmetic Under A Node (`depth - 1`, `remaining - n`)
def arithmetic_names(language: str, node: TreeSitterNode) -> frozenset[str]:
    return _operand_names(language, node, ARITHMETIC_OPERATORS)


# [L0] Names Used As Operands Of A Comparison Under A Node (`depth <= 0`, `depth < limit`)
def compared_names(language: str, node: TreeSitterNode) -> frozenset[str]:
    return _operand_names(language, node, COMPARISON_OPERATORS)


# [L1] Identifier Names Under Binary Expressions Whose Operator Is In The Given Set
def _operand_names(
    language: str, node: TreeSitterNode, operators: frozenset[str]
) -> frozenset[str]:
    binary = BINARY_NODES.get(language, frozenset())
    names: set[str] = set()
    stack = [node]
    while stack:
        current = stack.pop()
        stack.extend(current.named_children)
        if current.type in binary and any(_text(kid) in operators for kid in current.children):
            names |= _identifiers_under(language, current)
    return frozenset(names)


# [L2] Identifier Names Anywhere Under A Node
def _identifiers_under(language: str, node: TreeSitterNode) -> set[str]:
    identifiers = IDENTIFIER_NODES.get(language, frozenset())
    names: set[str] = set()
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type in identifiers:
            names.add(_text(current))
        stack.extend(current.named_children)
    return names


# [L3] Decoded Source Text Of One Node
def _text(node: TreeSitterNode) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")
