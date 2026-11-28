"""LLM-02: silent error handlers (Python/TS/JS/Swift) and Rust unwrap fallbacks."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    Confidence,
    is_test_path,
    iter_nodes,
    line_of,
    text_of,
    violation_at,
)
from topdown.core.rules.llm02_silence import in_cleanup_scope, is_silent_handler
from topdown.core.rules.rule_types import BlockRule
from topdown.core.ts_node import TreeSitterNode

HANDLER_TYPES = frozenset({"except_clause", "except_group_clause", "catch_clause", "catch_block"})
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
    "Verify .unwrap_or_default() in non-test code -> confirm an intentional Option empty-value "
    "contract; if Result, handle error or propagate instead of masking failure."
)
CATCH_SPEC = RuleSpec("LLM-02", "empty-catch")
UNWRAP_SPEC = RuleSpec("LLM-02", "panic-unwrap")
DEFAULT_SPEC = RuleSpec("LLM-02", "default-fallback")


# [L0] LLM-02/empty-catch Over Python, TS/JS, And Swift Handlers
def check_empty_catch(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    handlers = [node for node in iter_nodes(block.root_node) if node.type in HANDLER_TYPES]
    found = tuple(
        violation_at(
            block,
            line_of(node),
            CATCH_SPEC,
            message=SWALLOW_MESSAGE,
            confidence="review-candidate",
        )
        for node in handlers
        if is_silent_handler(block, node) and not in_cleanup_scope(block, node)
    )
    return RuleOutcome(found, frozenset())


# [L0] LLM-02/panic-unwrap For Rust .unwrap() Outside Tests
def check_panic_unwrap(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return _rust_method_calls(
        block, UNWRAP_SPEC, method="unwrap", message=UNWRAP_MESSAGE, confidence="structural"
    )


# [L0] LLM-02/default-fallback For Rust .unwrap_or_default() Outside Tests
def check_default_fallback(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return _rust_method_calls(
        block,
        DEFAULT_SPEC,
        method="unwrap_or_default",
        message=DEFAULT_MESSAGE,
        confidence="review-candidate",
    )


# [L1] Rust Calls To One Method Name, Skipping cfg(test) Lines And Test Paths
def _rust_method_calls(
    block: ParsedBlock, spec: RuleSpec, *, method: str, message: str, confidence: Confidence
) -> RuleOutcome:
    if block.spec.name != "rust" or is_test_path(block):
        return NO_OUTCOME
    methods = [_called_method(node) for node in iter_nodes(block.root_node)]
    hits = [
        field
        for field in methods
        if field is not None
        and text_of(block, field) == method
        and line_of(field) not in block.cfg_test_lines
    ]
    found: list[Violation] = [
        violation_at(block, line_of(field), spec, message=message, confidence=confidence)
        for field in hits
    ]
    return RuleOutcome(tuple(found), frozenset())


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
)
