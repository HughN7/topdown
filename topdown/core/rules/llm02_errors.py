"""LLM-02: silent error handlers, Rust unwrap fallbacks, and Swift `try?` swallows."""

from __future__ import annotations

from itertools import takewhile

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.fallbacks import TRY_OPTIONAL
from topdown.core.roles.quiet_logging import (
    EMPTY_COLLECTION_LITERALS,
    EXIT_CODE_LITERAL,
    LITERAL_KEYWORDS,
    LOG_CALLEE_NAMES,
    NUMBER_LITERAL,
    QUIET_TAIL_WORDS,
    QUOTED_LITERAL,
    RETURN_WORD,
)
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    Confidence,
    block_functions,
    code_children,
    iter_nodes,
    line_of,
    text_of,
    violation_at,
)
from topdown.core.rules.llm02_discard import DISCARD_SPEC, check_discarded_error
from topdown.core.rules.llm02_fallback import (
    rust_non_result_fn_names,
    rust_receiver_is_result,
    rust_result_fn_names,
    rust_saturating_fallback,
    swift_try_swallows,
)
from topdown.core.rules.llm02_force import swift_force_unwraps
from topdown.core.rules.llm02_rust_arms import rust_default_err_arms
from topdown.core.rules.llm02_silence import (
    in_cleanup_scope,
    in_single_cleanup_try,
    in_sleep_guard,
    in_test_fail_guard,
    silent_handler_kind,
)
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

HANDLER_TYPES = frozenset({"except_clause", "except_group_clause", "catch_clause", "catch_block"})
DEFAULT_METHODS = frozenset({"unwrap_or_default", "unwrap_or", "unwrap_or_else"})
SWALLOW_MESSAGE = (
    "Empty or silent error handler swallows errors -> catch a specific exception or propagate "
    "to L0; if isolating multi-resource cleanup/recovery, log or report failure so later "
    "cleanups still run."
)
UNWRAP_MESSAGE = (
    "Avoid .unwrap() in non-test code -> propagate with ?, match explicitly, or use "
    '.expect("invariant: ...") when a static invariant is proven.'
)
DEFAULT_MESSAGE = (
    "Result error swallowed by a default fallback (.unwrap_or_default() / .unwrap_or(..) / "
    ".unwrap_or_else(..)) in non-test code -> handle the Err or propagate with ? instead of "
    "masking the failure."
)
SWIFT_TRY_MESSAGE = (
    "Swift try? swallows the error (value discarded or defaulted with ??) in non-test code -> "
    "use do/catch and handle the error, or propagate with try instead of masking the failure."
)
SENTINEL_MESSAGE = (
    "Catch-all handler returns a typed default (null/undefined/nil/None/false/[]/{}) that hides "
    "the error -> handle or log the error, or propagate it, instead of returning a default."
)
CLEANUP_DISCARD_MESSAGE = (
    "Cleanup error swallowed by an empty catch -> handle the not-found case explicitly, "
    "or log the failure."
)
CLEANUP_DISCARD_LANGUAGES = frozenset({"python", "typescript", "tsx", "javascript", "swift"})
QUIET_MESSAGE = "Handler logs and continues -> handle the error, return it, or let it propagate."
CATCH_SPEC = RuleSpec("LLM-02", "empty-catch")
UNWRAP_SPEC = RuleSpec("LLM-02", "panic-unwrap")
DEFAULT_SPEC = RuleSpec("LLM-02", "default-fallback")
QUIET_SPEC = RuleSpec("LLM-02", "quiet-fallback")


# [L0] LLM-02/empty-catch Over Python, TS/JS, And Swift Catch-All Handlers With No Typed Default
def check_empty_catch(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    found = tuple(
        violation_at(
            block,
            line_of(node),
            CATCH_SPEC,
            message=SWALLOW_MESSAGE,
            confidence="review-candidate",
        )
        for node in _flagged_handlers(block, config, "empty")
    )
    return RuleOutcome(found, frozenset())


# [L0] LLM-02/panic-unwrap For Rust .unwrap() And Swift try!/force-unwrap Outside Tests
def check_panic_unwrap(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if block.spec.name == "swift":
        return swift_force_unwraps(block, config)
    return _rust_method_calls(
        block,
        UNWRAP_SPEC,
        config,
        method="unwrap",
        message=UNWRAP_MESSAGE,
        confidence="structural",
    )


# [L0] LLM-02/default-fallback For Rust Result Fallbacks, Swift `try?` Swallows, And Catch-All
# Handlers That Return A Typed Default (warn, review candidate)
def check_default_fallback(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if block.spec.name == "swift":
        primary = _swift_try_fallbacks(block, config)
    else:
        primary = _rust_result_fallbacks(block, config)
    sentinels = _rust_err_arm_defaults(block, config) + tuple(
        violation_at(
            block,
            line_of(node),
            DEFAULT_SPEC,
            message=SENTINEL_MESSAGE,
            confidence="review-candidate",
        )
        for node in _flagged_handlers(block, config, "sentinel")
    )
    return RuleOutcome(primary.violations + sentinels, frozenset())


# [L0] LLM-02/quiet-fallback For Catch And Except Handlers Of Any Type That Log And Carry On (warn)
def check_quiet_fallback(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    reported_starts: set[int] = set()
    for kind in ("empty", "sentinel"):
        reported_starts.update(node.start_byte for node in _flagged_handlers(block, config, kind))
    reported = frozenset(reported_starts)
    found = tuple(
        violation_at(
            block,
            line_of(node),
            QUIET_SPEC,
            message=QUIET_MESSAGE,
            confidence="review-candidate",
        )
        for node in _quiet_handlers(block)
        if node.start_byte not in reported
    )
    return RuleOutcome(found, frozenset())


# [L1] Handlers Of Any Exception Type Whose Body Is One Or More Logging Calls, Then At Most One
# Quiet Tail Statement
def _quiet_handlers(block: ParsedBlock) -> list[TreeSitterNode]:
    return [
        node
        for node in iter_nodes(block.root_node)
        if node.type in HANDLER_TYPES and _is_quiet_body(block, _handler_body(block, node))
    ]


# [L2] The Body Of A Handler: the Python `block`, the TS `body` field, or the Swift `statements`
def _handler_body(block: ParsedBlock, node: TreeSitterNode) -> TreeSitterNode | None:
    if node.type == "catch_clause":
        return node.child_by_field_name("body")
    if node.type == "catch_block":
        return next((kid for kid in node.named_children if kid.type == "statements"), None)
    kids = code_children(block, node)
    return kids[-1] if kids and kids[-1].type == "block" else None


# [L2] Whether A Handler Body Logs At Least Once, then ends or ends with one quiet tail statement
def _is_quiet_body(block: ParsedBlock, body: TreeSitterNode | None) -> bool:
    if body is None:
        return False
    texts = [text_of(block, kid).strip().rstrip(";").strip() for kid in code_children(block, body)]
    logs = list(takewhile(lambda text: _is_log_call(block, text), texts))
    if not logs:
        return False
    tail = texts[len(logs) :]
    return not tail or (len(tail) == 1 and _is_quiet_tail(block, tail[0]))


# [L3] Whether A Statement Calls A Logger: its callee names one as a dotted segment, or is one
def _is_log_call(block: ParsedBlock, text: str) -> bool:
    names = LOG_CALLEE_NAMES.get(block.spec.name, frozenset())
    callee = text.partition("(")[0].strip().lower()
    receivers = [segment.strip("_") for segment in callee.split(".")[:-1]]
    return callee in names or any(receiver in names for receiver in receivers)


# [L3] Whether A Final Statement Lets Code Go On Without The Error: pass, continue, a bare return,
# or a return of a literal (a keyword, a number, a quoted string or an empty collection). Error
# exits are no quiet tail: a positive integer return (an exit code), and any exit call such as
# sys.exit, process.exit or exit, which is no pass, continue or return at all.
def _is_quiet_tail(block: ParsedBlock, text: str) -> bool:
    if text in QUIET_TAIL_WORDS:
        return True
    if RETURN_WORD.match(text) is None:
        return False
    value = text.removeprefix("return").strip()
    if EXIT_CODE_LITERAL.fullmatch(value) is not None:
        return False
    literals = LITERAL_KEYWORDS.get(block.spec.name, frozenset())
    return (
        value == ""
        or value in literals
        or value in EMPTY_COLLECTION_LITERALS
        or NUMBER_LITERAL.fullmatch(value) is not None
        or QUOTED_LITERAL.fullmatch(value) is not None
    )


# [L1] Catch-All Handlers Whose Silence Kind ("empty" or "sentinel") No Exemption Clears
def _flagged_handlers(block: ParsedBlock, config: TopdownConfig, kind: str) -> list[TreeSitterNode]:
    return [
        node
        for node in _candidate_handlers(block, config, kind)
        if not (kind == "empty" and in_single_cleanup_try(block, node))
    ]


# [L0] LLM-02/discarded-error Over Discarded Errors, Plus An Empty Catch Around One Cleanup Call
def check_discards_and_cleanup(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    base = check_discarded_error(block, config)
    if block.spec.name not in CLEANUP_DISCARD_LANGUAGES or is_test_path(block.file_path, config):
        return base
    cleanups = tuple(
        violation_at(
            block,
            line_of(node),
            DISCARD_SPEC,
            message=CLEANUP_DISCARD_MESSAGE,
            confidence="review-candidate",
        )
        for node in _candidate_handlers(block, config, "empty")
        if in_single_cleanup_try(block, node)
    )
    return RuleOutcome(base.violations + cleanups, base.used_directive_lines)


# [L2] Catch-All Handlers Of One Silence Kind That Survive Every Exemption But The Cleanup Try
def _candidate_handlers(
    block: ParsedBlock, config: TopdownConfig, kind: str
) -> list[TreeSitterNode]:
    test_file = is_test_path(block.file_path, config)
    return [
        node
        for node in iter_nodes(block.root_node)
        if node.type in HANDLER_TYPES
        and silent_handler_kind(block, node) == kind
        and not in_cleanup_scope(block, node)
        and not in_sleep_guard(block, node)
        and not (test_file and in_test_fail_guard(block, node))
    ]


# [L1] Rust `.unwrap_or_default()` / `.unwrap_or(..)` Whose Receiver Is A Result, Outside Tests
def _rust_result_fallbacks(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if block.spec.name != "rust" or is_test_path(block.file_path, config):
        return NO_OUTCOME
    fields = _rust_method_fields(block, DEFAULT_METHODS)
    if not fields:
        return NO_OUTCOME
    result_fns = rust_result_fn_names(block)
    vetoed_fns = rust_non_result_fn_names(block)
    test_lines = _test_lines(block)
    found: list[Violation] = []
    for field in fields:
        owner = field.parent
        receiver = owner.child_by_field_name("value") if owner is not None else None
        if not rust_receiver_is_result(block, receiver, result_fns, vetoed_fns):
            continue
        if rust_saturating_fallback(block, field) or line_of(field) in test_lines:
            continue
        found.append(
            violation_at(
                block,
                line_of(field),
                DEFAULT_SPEC,
                message=DEFAULT_MESSAGE,
                confidence="review-candidate",
            )
        )
    return RuleOutcome(tuple(found), frozenset())


# [L1] Rust `Err(_) => <default>` Arms Outside Tests
def _rust_err_arm_defaults(block: ParsedBlock, config: TopdownConfig) -> tuple[Violation, ...]:
    if block.spec.name != "rust" or is_test_path(block.file_path, config):
        return ()
    test_lines = _test_lines(block)
    return tuple(
        violation_at(
            block,
            line_of(node),
            DEFAULT_SPEC,
            message=DEFAULT_MESSAGE,
            confidence="review-candidate",
        )
        for node in rust_default_err_arms(block)
        if line_of(node) not in test_lines
    )


# [L1] Swift `try?` Whose Optional Is Discarded Or Defaulted, Outside Tests And Cleanup Scopes
def _swift_try_fallbacks(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if block.spec.name != "swift" or is_test_path(block.file_path, config):
        return NO_OUTCOME
    test_lines = _test_lines(block)
    found = tuple(
        violation_at(
            block,
            line_of(node),
            DEFAULT_SPEC,
            message=SWIFT_TRY_MESSAGE,
            confidence="review-candidate",
        )
        for node in iter_nodes(block.root_node)
        if node.type == TRY_OPTIONAL.expression_node
        and swift_try_swallows(block, node)
        and line_of(node) not in test_lines
        and not in_cleanup_scope(block, node)
    )
    return RuleOutcome(found, frozenset())


# [L1] Rust Calls To One Method Name, Skipping Test Paths, Test Items, And cfg(test) Lines
def _rust_method_calls(
    block: ParsedBlock,
    spec: RuleSpec,
    config: TopdownConfig,
    *,
    method: str,
    message: str,
    confidence: Confidence,
) -> RuleOutcome:
    if block.spec.name != "rust" or is_test_path(block.file_path, config):
        return NO_OUTCOME
    fields = _rust_method_fields(block, frozenset({method}))
    if not fields:
        return NO_OUTCOME
    test_lines = _test_lines(block)
    found: list[Violation] = [
        violation_at(block, line_of(field), spec, message=message, confidence=confidence)
        for field in fields
        if line_of(field) not in test_lines
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L2] Method-Name Nodes Of Rust `value.method()` Calls Whose Name Is One Of `methods`
def _rust_method_fields(block: ParsedBlock, methods: frozenset[str]) -> list[TreeSitterNode]:
    fields = [_called_method(node) for node in iter_nodes(block.root_node)]
    return [field for field in fields if field is not None and text_of(block, field) in methods]


# [L2] Lines Inside Rust Test Items (test/bench functions, cfg(test) spans) Plus cfg(test) Lines
def _test_lines(block: ParsedBlock) -> frozenset[int]:
    spans = [
        range(entry.start_line, entry.end_line + 1)
        for entry in block_functions(block)
        if is_test_item(block, entry)
    ]
    return block.cfg_test_lines.union(*spans)


# [L3] Method-Name Node Of A Rust `value.method()` Call Expression
def _called_method(node: TreeSitterNode) -> TreeSitterNode | None:
    if node.type != "call_expression":
        return None
    target = node.child_by_field_name("function")
    if target is None or target.type != "field_expression":
        return None
    return target.child_by_field_name("field")


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(CATCH_SPEC, check_empty_catch),
    BlockRule(UNWRAP_SPEC, check_panic_unwrap),
    BlockRule(DEFAULT_SPEC, check_default_fallback),
    BlockRule(DISCARD_SPEC, check_discards_and_cleanup),
    BlockRule(QUIET_SPEC, check_quiet_fallback),
)
