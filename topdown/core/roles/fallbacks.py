"""Roles for the LLM-02 default-fallback and empty-catch exemptions.

Each exemption is written once in the rule code against a role. This module holds only the
per-language data that maps a language's node types and callee names onto those roles.

Roles:
- SLEEP_CALL: a cancellation-tolerant sleep. Callee names are dotted and matched on a segment
  boundary, so `tokio.time.sleep` also matches a `time::sleep` callee.
- BODY: node types of the try/do body that a catch handler guards.
- AWAIT, CALL: await and call expression node types.
- CANCEL_CLAUSE: exception names an explicit handler must catch before a catch-all around a sleep
  counts as cancellation-tolerant. Empty means the language does not require one.
"""

from __future__ import annotations

from dataclasses import dataclass

_JS_SLEEP_CALLS = frozenset({"sleep", "setTimeout"})


@dataclass(frozen=True)
class SleepGuardRoles:
    """Per-language roles that make a catch around an awaited sleep a tolerant guard."""

    sleep_calls: frozenset[str] = frozenset()
    body_nodes: frozenset[str] = frozenset()
    await_nodes: frozenset[str] = frozenset()
    call_nodes: frozenset[str] = frozenset()
    cancel_clauses: frozenset[str] = frozenset()


_JS_GUARD = SleepGuardRoles(
    sleep_calls=_JS_SLEEP_CALLS,
    body_nodes=frozenset({"statement_block"}),
    await_nodes=frozenset({"await_expression"}),
    call_nodes=frozenset({"call_expression"}),
)

# Rust has no catch handler in LLM-02/empty-catch, so body_nodes stays empty and the Rust sleep
# mapping is inert until a Rust handler node is added to the rule.
SLEEP_GUARDS: dict[str, SleepGuardRoles] = {
    "swift": SleepGuardRoles(
        sleep_calls=frozenset({"Task.sleep"}),
        body_nodes=frozenset({"statements"}),
        await_nodes=frozenset({"await_expression"}),
        call_nodes=frozenset({"call_expression"}),
    ),
    "typescript": _JS_GUARD,
    "tsx": _JS_GUARD,
    "javascript": _JS_GUARD,
    "python": SleepGuardRoles(
        sleep_calls=frozenset({"asyncio.sleep"}),
        body_nodes=frozenset({"block"}),
        await_nodes=frozenset({"await"}),
        call_nodes=frozenset({"call"}),
        cancel_clauses=frozenset({"CancelledError", "asyncio.CancelledError"}),
    ),
    "rust": SleepGuardRoles(
        sleep_calls=frozenset({"tokio.time.sleep", "time.sleep"}),
        await_nodes=frozenset({"await_expression"}),
        call_nodes=frozenset({"call_expression"}),
    ),
}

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
