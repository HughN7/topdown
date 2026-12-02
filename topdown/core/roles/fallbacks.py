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
- THROW: throw statements (`throw`, `raise`). A test-file catch whose try body ends in one is an
  expected-throw guard. LOOP: loop statements whose trailing body is searched for that throw.
- SATURATING: Rust `try_from`/`try_into` conversions whose `.unwrap_or(CONST)` clamps to a bound.
- DROPPED_ENTITY: Rust `.update(..)`/`.read_with(..)`/`.update_window(..)`/`.update_in(..)` on an
  entity or window handle, matched anywhere in the receiver chain, and only when the call takes a
  closure argument (the gpui shape `handle.update(cx, |..| ..)`). The Err means the entity was
  dropped, so a fallback is the intended outcome, not a masked failure.
- DISCARDED_RESULT: a fallible call whose result is thrown away on purpose-looking syntax: Rust
  `let _ = f();`, `f().ok();` and an empty `Err(_) => {}` arm, Go `_ = f()`, Zig `catch {}`.
- ENV_VAR: Rust `env::var(..)`. `env::var(..).ok()` chains treat a missing variable as the default.
- DECODER_DEFAULT (Swift): `(try? container.decode(..)) ?? <literal>` inside `init(from:)`.
- AWAITED_VALUE (Swift): `_ = try? await <x>.value` discards a finished task's value on purpose.
- INTENT (R10b): the word count and stoplist that make a handler's comment explain intent. A
  comment directly before the `catch` keyword counts too.
- CATCH_ALL (H5): a catch-all handler is one with no specific error type. Swift names its specific
  error types in a pattern (`catch is X`); SWIFT_CATCH_ALL_TYPES still catch every error.
- CLEANUP_CALL (H5): best-effort cleanup callees. A try whose body is one such call, with an empty
  catch, is exempt.
- SENTINEL (H5): typed defaults. A catch-all whose only statement returns one is a default
  fallback (warn), not an empty swallow (block).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_JS_SLEEP_CALLS = frozenset({"sleep", "setTimeout"})
_JS_LOOP_CONTROL = frozenset({"break_statement", "continue_statement", "return_statement"})
# Words that make a loop-control statement trivial. `return` is trivial only without a value.
LOOP_CONTROL_WORDS = frozenset({"break", "continue"})
# TEST_FAIL: matched on a dotted segment boundary like SLEEP_CALL, so `self.fail(` is `fail(`.
TEST_FAIL_CALLS = frozenset({"assert.fail", "expect.fail", "fail"})
# INTENT (R10b): a comment-only handler is exempt only when its comment states intent, meaning
# more than three words (MIN_INTENT_WORDS) that are not all INTENT_STOPLIST tokens (`# ignore`,
# `// noop`).
MIN_INTENT_WORDS = 4
INTENT_STOPLIST = frozenset(
    {
        "ignore",
        "ignored",
        "noop",
        "no-op",
        "nothing",
        "todo",
        "pass",
        "empty",
        "swallow",
        "silent",
    }
)
# CLEANUP_CALL: best-effort cleanup callees, matched on the final segment of the callee (`fs.rm`,
# `FileManager.default.removeItem(at:)`, `conn.close`). A failed cleanup is ignored on purpose.
CLEANUP_CALLS = frozenset(
    {"rm", "rmSync", "unlink", "rmdir", "close", "kill", "removeItem", "remove_file"}
)
# SENTINEL: typed defaults, spelled per language (null/undefined, nil, None/False, false, and the
# empty collections). A catch-all whose only statement returns one is a default fallback.
SENTINEL_RETURNS = frozenset({"null", "undefined", "nil", "None", "false", "False", "[]", "{}"})
# CATCH_ALL (Swift): error types that still catch every error when named in a `catch` pattern.
SWIFT_CATCH_ALL_TYPES = frozenset({"Error", "NSError"})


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
    throw_nodes: frozenset[str] = frozenset()
    throw_words: frozenset[str] = frozenset()
    loop_nodes: frozenset[str] = frozenset()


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
    throw_nodes=frozenset({"throw_statement"}),
    throw_words=frozenset({"throw"}),
    loop_nodes=frozenset({"for_in_statement", "for_statement", "while_statement", "do_statement"}),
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
        # Swift `throw` is a control_transfer_statement, shared with return/break/continue.
        throw_nodes=frozenset({"control_transfer_statement"}),
        throw_words=frozenset({"throw"}),
        loop_nodes=frozenset({"for_statement", "while_statement", "repeat_while_statement"}),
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
        throw_nodes=frozenset({"raise_statement"}),
        throw_words=frozenset({"raise"}),
        loop_nodes=frozenset({"for_statement", "while_statement"}),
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
# ENV_VAR: a missing environment variable is the expected default case, so `env::var(..).ok()` is
# not a masked failure. Only the `.ok()` chain is exempt, not a bare `env::var(..).unwrap_or(..)`.
RUST_ENV_VAR_PATHS = frozenset({"env.var"})
# DROPPED_ENTITY: gpui-style `handle.update(..)` / `handle.read_with(..)` / `update_window(..)` /
# `update_in(..)` return a Result that only fails when the entity or window was dropped. The
# fallback there is the intended outcome.
RUST_DROPPED_ENTITY_METHODS = frozenset({"update", "read_with", "update_window", "update_in"})
RUST_CLOSURE_NODES = frozenset({"closure_expression"})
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
    closure discards its single expression). A `Task { }` closure is not in that list: its value
    goes to the Task handle, which `llm02_fallback` counts as dropped only for a bare statement or
    `_ =`, unless that statement is the lone returned expression of a `->` function.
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
    # DECODER_DEFAULT: `init(from decoder: Decoder)` headers, `container.decode(..)` calls, and the
    # literal right operands of `??` that a decoder default may use (`true`, `1`, `.system`, `-1`).
    init_node: str = "init_declaration"
    decoder_init_header: re.Pattern[str] = re.compile(r"\binit\s*\(\s*from\b")
    decode_member: str = "decode"
    default_literal_nodes: frozenset[str] = frozenset(
        {"boolean_literal", "integer_literal", "real_literal", "line_string_literal"}
    )
    prefix_node: str = "prefix_expression"
    # Text of a prefix operand that is a literal in disguise: an implicit member (`.system`) or a
    # negated number (`-1`).
    default_prefix_text: re.Pattern[str] = re.compile(r"\.[A-Za-z_]\w*|-\s*\d[\d_.]*")
    # AWAITED_VALUE: `_ = try? await <x>.value`
    await_node: str = "await_expression"
    awaited_member: str = "value"


TRY_OPTIONAL = TryOptionalRoles()


@dataclass(frozen=True)
class DiscardedResultRoles:
    """DISCARDED_RESULT node types and fallible-call evidence for one language.

    `discard_name` is the blank identifier that throws a value away. `statement_nodes` hold the
    discarding statement (Rust `let _ =`, Go `_ =`). `catch_nodes` are Zig-style catch expressions
    whose handler block is empty. `fallible_calls` are callee names known to return an error even
    with no same-file definition (a stdlib list), matched on the final segment.
    """

    discard_name: str = "_"
    statement_nodes: frozenset[str] = frozenset()
    catch_nodes: frozenset[str] = frozenset()
    empty_block_node: str = "block"
    fallible_calls: frozenset[str] = frozenset()


# Rust calls that return a Result but are absent from RUST_RESULT_CALLS: channel and writer sends.
RUST_DISCARD_FALLIBLE_CALLS = frozenset({"send", "try_send", "write_all", "flush", "shutdown"})
RUST_DISCARD = DiscardedResultRoles(
    statement_nodes=frozenset({"let_declaration"}),
    fallible_calls=RUST_DISCARD_FALLIBLE_CALLS,
)
# Rust match arm `Err(_) => {}`: the arm pattern's constructor, its payload, and the empty body.
RUST_ERR_ARM_NODES = ("match_arm", "match_pattern", "tuple_struct_pattern")
RUST_ERR_CONSTRUCTOR = "Err"
# Go `_ = f()`: the error is only evidenced by a same-file declaration whose last result is `error`
# or by this stdlib list of names that return one.
GO_DISCARD = DiscardedResultRoles(
    statement_nodes=frozenset({"assignment_statement"}),
    fallible_calls=frozenset(
        {
            "Close",
            "Remove",
            "RemoveAll",
            "Write",
            "WriteString",
            "WriteFile",
            "Flush",
            "Setenv",
            "Unsetenv",
            "Chdir",
            "Mkdir",
            "MkdirAll",
            "Rename",
            "Truncate",
            "Sync",
            "Copy",
            "Marshal",
            "Unmarshal",
            "Decode",
            "Encode",
            "Seek",
            "Chmod",
            "Walk",
        }
    ),
)
GO_ERROR_TYPE = "error"
GO_FUNCTION_NODES = frozenset({"function_declaration", "method_declaration"})
# Zig `catch {}` / `catch |_| {}`: any call's error swallowed by an empty handler block.
ZIG_DISCARD = DiscardedResultRoles(catch_nodes=frozenset({"catch_expression"}))
