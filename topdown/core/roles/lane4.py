"""Task 0.27c lane 4 roles: exemption data for call-depth, dead-private and type-laundering.

Predicates live in the rule modules; the language-specific names they match are data here.
"""

from __future__ import annotations

# Role PACKAGE_PRIVATE_BY_CONVENTION: languages whose leading-underscore module-level names are
# package-private by convention and may be imported by sibling modules. A single-file scan cannot
# see those imports, so LLM-06/dead-private skips them until the Phase 3 workspace pass.
PACKAGE_PRIVATE_BY_CONVENTION: frozenset[str] = frozenset({"python"})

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
