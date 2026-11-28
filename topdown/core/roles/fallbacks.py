"""Roles for the LLM-02 default-fallback exemptions.

Each exemption is written once in the rule code against a role. This module holds only the
per-language data that maps a language's node types and callee names onto those roles.
"""

from __future__ import annotations

from dataclasses import dataclass

# RESULT_CALL: Rust calls that return a Result, matched on the method or final path segment.
RUST_RESULT_CALLS = frozenset(
    {"parse", "try_into", "try_from", "from_str", "from_utf8", "from_slice", "read_to_string"}
)
# RESULT_PATH: qualified Rust calls that return a Result, matched on a dotted path suffix.
RUST_RESULT_PATHS = frozenset({"env.var"})
# RESULT_TO_OPTION: `.ok()` turns a Result into an Option and drops the Err. Option has no `.ok()`.
RUST_RESULT_TO_OPTION = "ok"


@dataclass(frozen=True)
class TryOptionalRoles:
    """Swift `try?` syntax: an optional-try expression whose optional is discarded or defaulted.

    Swift-only syntax (`try?` and `??` have no counterpart elsewhere in the rule's languages), so
    these node names are recorded here as data rather than as rule logic.
    """

    expression_node: str = "try_expression"
    operator_node: str = "try_operator"
    operator_text: str = "try?"
    default_node: str = "nil_coalescing_expression"
    wrapper_nodes: frozenset[str] = frozenset({"tuple_expression"})
    statement_nodes: frozenset[str] = frozenset({"statements"})
    assign_node: str = "="
    discard_text: str = "_"


TRY_OPTIONAL = TryOptionalRoles()
