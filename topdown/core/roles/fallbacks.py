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
- STATEMENT_WRAPPER: statement nodes whose last named child is the statement's expression (an
  expression statement, or Swift's `try` expression that wraps `await`).
- LOOP_CONTROL: statement nodes that may be trivial loop control (`break`, `continue`, bare
  `return`) inside a sleep-only guarded body.
- TIMER_PROMISE (JS/TS): `new Promise(executor)` whose executor body is only a SLEEP_CALL, such as
  `await new Promise((r) => setTimeout(r, ms))`. It counts as an awaited sleep.
- TEST_FAIL: explicit test-failure calls. A catch in a test file that guards a try body calling one
  is an assertion guard, not a swallowed error.
- SATURATING: Rust `try_from`/`try_into` conversions whose `.unwrap_or(CONST)` clamps to a bound.
"""

from __future__ import annotations

from dataclasses import dataclass

_JS_SLEEP_CALLS = frozenset({"sleep", "setTimeout"})
_JS_LOOP_CONTROL = frozenset({"break_statement", "continue_statement", "return_statement"})
# Words that make a loop-control statement trivial. `return` is trivial only without a value.
LOOP_CONTROL_WORDS = frozenset({"break", "continue"})
# TEST_FAIL: matched on a dotted segment boundary like SLEEP_CALL, so `self.fail(` is `fail(`.
TEST_FAIL_CALLS = frozenset({"assert.fail", "expect.fail", "fail"})


@dataclass(frozen=True)
class SleepGuardRoles:
    """Per-language roles that make a catch around an awaited sleep a tolerant guard."""

    sleep_calls: frozenset[str] = frozenset()
    body_nodes: frozenset[str] = frozenset()
    await_nodes: frozenset[str] = frozenset()
    call_nodes: frozenset[str] = frozenset()
    cancel_clauses: frozenset[str] = frozenset()
    statement_wrappers: frozenset[str] = frozenset()
    loop_control_nodes: frozenset[str] = frozenset()
    constructor_nodes: frozenset[str] = frozenset()
    promise_constructors: frozenset[str] = frozenset()
    executor_nodes: frozenset[str] = frozenset()
    argument_nodes: frozenset[str] = frozenset()


_JS_GUARD = SleepGuardRoles(
    sleep_calls=_JS_SLEEP_CALLS,
    body_nodes=frozenset({"statement_block"}),
    await_nodes=frozenset({"await_expression"}),
    call_nodes=frozenset({"call_expression"}),
    statement_wrappers=frozenset({"expression_statement"}),
    loop_control_nodes=_JS_LOOP_CONTROL,
    constructor_nodes=frozenset({"new_expression"}),
    promise_constructors=frozenset({"Promise"}),
    executor_nodes=frozenset({"arrow_function", "function_expression", "function"}),
    argument_nodes=frozenset({"arguments"}),
)

# Rust has no catch handler in LLM-02/empty-catch, so body_nodes stays empty and the Rust sleep
# mapping is inert until a Rust handler node is added to the rule.
SLEEP_GUARDS: dict[str, SleepGuardRoles] = {
    "swift": SleepGuardRoles(
        sleep_calls=frozenset({"Task.sleep"}),
        body_nodes=frozenset({"statements"}),
        await_nodes=frozenset({"await_expression"}),
        call_nodes=frozenset({"call_expression"}),
        statement_wrappers=frozenset({"try_expression"}),
        loop_control_nodes=frozenset({"control_transfer_statement"}),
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
        statement_wrappers=frozenset({"expression_statement"}),
        loop_control_nodes=_JS_LOOP_CONTROL,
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
RUST_RESULT_PATHS = frozenset(
    {
        "env.var",
        "fs.read",
        "fs.read_to_string",
        "fs.write",
        "fs.copy",
        "fs.rename",
        "fs.metadata",
        "fs.read_dir",
        "fs.canonicalize",
        "fs.create_dir",
        "fs.create_dir_all",
        "fs.remove_file",
        "File.open",
        "File.create",
    }
)
# RESULT_TO_OPTION: `.ok()` turns a Result into an Option and drops the Err. Option has no `.ok()`.
RUST_RESULT_TO_OPTION = "ok"
# RESULT_ADAPTER: Result-preserving methods. A receiver is looked through them to the value they
# wrap, so `read(p).map_err(..).unwrap_or_default()` is judged on `read(p)`.
RUST_RESULT_ADAPTERS = frozenset({"map", "map_err", "and_then", "or_else"})
# SATURATING: a `try_from`/`try_into` conversion whose `.unwrap_or(CONST)` clamps an out-of-range
# value to a named bound (`u64::MAX`, `LIMIT`). The fallback is the saturation, not a masked error.
RUST_SATURATING_CONVERSIONS = frozenset({"try_from", "try_into"})
RUST_SATURATING_METHOD = "unwrap_or"


@dataclass(frozen=True)
class TryOptionalRoles:
    """Swift `try?` syntax: an optional-try expression whose optional is discarded or defaulted.

    Swift-only syntax (`try?` and `??` have no counterpart elsewhere in the rule's languages), so
    these node names are recorded here as data rather than as rule logic.

    `implicit_return_owners` are bodies whose lone expression is the returned value (computed
    property, getter). A function body does so only when it declares a `->` return type. A closure
    does so too, unless it is passed to one of `discarding_closure_calls` (a Void `forEach`
    closure discards its single expression).
    """

    expression_node: str = "try_expression"
    operator_node: str = "try_operator"
    operator_text: str = "try?"
    default_node: str = "nil_coalescing_expression"
    wrapper_nodes: frozenset[str] = frozenset({"tuple_expression"})
    statement_nodes: frozenset[str] = frozenset({"statements"})
    assign_node: str = "="
    discard_text: str = "_"
    function_body_node: str = "function_body"
    function_node: str = "function_declaration"
    return_arrow: str = "->"
    implicit_return_owners: frozenset[str] = frozenset({"computed_property", "computed_getter"})
    closure_node: str = "lambda_literal"
    closure_wrapper_nodes: frozenset[str] = frozenset(
        {"call_suffix", "value_arguments", "value_argument"}
    )
    call_node: str = "call_expression"
    callee_identifier_node: str = "simple_identifier"
    navigation_node: str = "navigation_expression"
    navigation_suffix_node: str = "navigation_suffix"
    discarding_closure_calls: frozenset[str] = frozenset({"forEach", "each"})


TRY_OPTIONAL = TryOptionalRoles()
