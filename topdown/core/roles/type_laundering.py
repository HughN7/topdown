"""Role TYPE_LAUNDERING exemptions: a cast whose value is a host object, a type guard or a probe.

Predicates live in `canon03_types.py`; the host global names, grammar node types and operator
spellings they match are data here.
"""

from __future__ import annotations

# Role PLATFORM_GLOBAL_ROOT: identifiers naming a host-provided global object. A type cast whose
# value is reached from one of these is a binding to the host, not an untyped value.
PLATFORM_GLOBAL_ROOTS: frozenset[bytes] = frozenset({b"globalThis", b"window", b"navigator"})

# TypeScript grammar node types that pass their value through from a child node. The value is the
# child under the named field, or the first named child when the field is None (parentheses, `x!`).
GLOBAL_CHAIN_OPERANDS: dict[str, str | None] = {
    "member_expression": "object",
    "call_expression": "function",
    "parenthesized_expression": None,
    "non_null_expression": None,
}

# Role TYPE_GUARD_RETURN: the grammar node under a function's `return_type` field for `x is T`.
# A cast inside such a function is the body of a runtime type test, not an untyped value.
TYPE_GUARD_RETURN_NODES: frozenset[str] = frozenset({"type_predicate_annotation"})

# Role IDENTITY_COMPARISON: equality operators that compare two values by identity or shape of the
# same reference. A cast that is one operand names the object it is compared with, nothing more.
IDENTITY_COMPARISON_OPERATORS: frozenset[str] = frozenset({"===", "!=="})

# Role FEATURE_PROBE: `typeof <value> === 'function'` asks whether a host object offers a member.
# The probed value is the operand of the `typeof` operator, compared with one of these literals.
FEATURE_PROBE_TYPEOF_OPERATOR = "typeof"
FEATURE_PROBE_EQUALITY_OPERATOR = "==="
FEATURE_PROBE_LITERALS: frozenset[str] = frozenset({"'function'", '"function"'})

# Role FEATURE_PROBE_PASS_THROUGH: wrappers whose value is their single value operand, walked from a
# cast up to the expression that probes it (`typeof (x as T).member`, `const f = (x as T).member`).
FEATURE_PROBE_PASS_THROUGH: frozenset[str] = frozenset(
    {"parenthesized_expression", "member_expression", "non_null_expression"}
)

# Role NAMED_TUPLE_ELEMENT: the grammar node a labeled tuple element parses as (TypeScript's
# `[start: number, end: number]` is parameter-shaped, with a name field). A tuple type whose
# elements all carry this role names each element, so it is not an anonymous tuple.
NAMED_TUPLE_ELEMENT_NODES: frozenset[str] = frozenset({"required_parameter", "optional_parameter"})

# Role TYPE_PARAMETER_DECLARATION: a function, method, arrow or class declares its generic names
# under the `type_parameters` field, one `type_parameter` node per name, each with a `name` field.
TYPE_PARAMETERS_FIELD = "type_parameters"
TYPE_PARAMETER_NODE = "type_parameter"
TYPE_PARAMETER_NAME_FIELD = "name"
