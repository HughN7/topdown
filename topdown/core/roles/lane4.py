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
