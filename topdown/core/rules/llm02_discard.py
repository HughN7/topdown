"""LLM-02/discarded-error: a fallible result thrown away (Rust, Go, Zig), via DISCARDED_RESULT."""

from __future__ import annotations

from collections.abc import Callable

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec
from topdown.core.roles.fallbacks import (
    GO_DISCARD,
    GO_ERROR_TYPE,
    GO_FUNCTION_NODES,
    RUST_DISCARD,
    RUST_DISCARD_FALLIBLE_CALLS,
    RUST_ERR_ARM_NODES,
    RUST_ERR_CONSTRUCTOR,
    RUST_RESULT_TO_OPTION,
    ZIG_DISCARD,
)
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    block_functions,
    code_children,
    iter_nodes,
    line_of,
    text_of,
    violation_at,
)
from topdown.core.rules.llm02_fallback import (
    rust_non_result_fn_names,
    rust_receiver_is_result,
    rust_result_fn_names,
)
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

DISCARD_SPEC = RuleSpec("LLM-02", "discarded-error")
DISCARD_MESSAGE = (
    "Fallible result discarded (`let _ =`, `.ok();`, `Err(_) => {}`, `_ = f()`, `catch {}`) -> "
    "handle the error, propagate it, or log it so the failure is not silent."
)


# [L0] LLM-02/discarded-error Over Rust, Go And Zig Discarded Errors Outside Tests
def check_discarded_error(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if is_test_path(block.file_path, config):
        return NO_OUTCOME
    finders: dict[str, Callable[[ParsedBlock], list[TreeSitterNode]]] = {
        "rust": _rust_discards,
        "go": _go_discards,
        "zig": _zig_discards,
    }
    finder = finders.get(block.spec.name)
    if finder is None:
        return NO_OUTCOME
    skipped = _rust_test_lines(block) if block.spec.name == "rust" else frozenset()
    found = tuple(
        violation_at(
            block,
            line_of(node),
            DISCARD_SPEC,
            message=DISCARD_MESSAGE,
            confidence="review-candidate",
        )
        for node in finder(block)
        if line_of(node) not in skipped
    )
    return RuleOutcome(found, frozenset())


# [L1] Rust `let _ = <fallible>;`, `<Result>.ok();` statements and empty `Err(_) => {}` arms
def _rust_discards(block: ParsedBlock) -> list[TreeSitterNode]:
    result_fns = rust_result_fn_names(block)
    vetoed_fns = rust_non_result_fn_names(block)
    return [
        node
        for node in iter_nodes(block.root_node)
        if _is_rust_discard(block, node, result_fns, vetoed_fns)
    ]


# [L2] Whether A Rust Node Is A `let _ =` of a fallible value, a `.ok();` statement or an empty
# `Err(_)` arm
def _is_rust_discard(
    block: ParsedBlock,
    node: TreeSitterNode,
    result_fns: frozenset[str],
    vetoed_fns: frozenset[str],
) -> bool:
    if node.type == RUST_ERR_ARM_NODES[0]:
        return _is_empty_err_arm(block, node)
    if node.type == "expression_statement":
        return _is_ok_statement(block, node, result_fns, vetoed_fns)
    if node.type not in RUST_DISCARD.statement_nodes or not _binds_blank(block, node):
        return False
    value = node.child_by_field_name("value")
    return _is_send_call(block, value) or rust_receiver_is_result(
        block, value, result_fns, vetoed_fns
    )


# [L3] Whether An Expression Is A channel or writer call (`tx.send(..)`) that returns a Result
def _is_send_call(block: ParsedBlock, expression: TreeSitterNode | None) -> bool:
    if expression is None or expression.type != "call_expression":
        return False
    callee = expression.child_by_field_name("function")
    method = callee.child_by_field_name("field") if callee is not None else None
    return method is not None and text_of(block, method) in RUST_DISCARD_FALLIBLE_CALLS


# [L3] Whether A Rust `let` Binds The Blank Pattern `_`
def _binds_blank(block: ParsedBlock, node: TreeSitterNode) -> bool:
    pattern = node.child_by_field_name("pattern")
    return pattern is not None and text_of(block, pattern) == RUST_DISCARD.discard_name


# [L3] Whether An Expression Statement Is `<Result>.ok();`: the Err is dropped, the Ok ignored
def _is_ok_statement(
    block: ParsedBlock,
    node: TreeSitterNode,
    result_fns: frozenset[str],
    vetoed_fns: frozenset[str],
) -> bool:
    kids = code_children(block, node)
    call = kids[0] if len(kids) == 1 else None
    callee = call.child_by_field_name("function") if call is not None else None
    if call is None or call.type != "call_expression" or callee is None:
        return False
    method = callee.child_by_field_name("field") if callee.type == "field_expression" else None
    if method is None or text_of(block, method) != RUST_RESULT_TO_OPTION:
        return False
    return rust_receiver_is_result(block, call, result_fns, vetoed_fns)


# [L3] Whether A Rust Match Arm Is `Err(<anything>) => {}`: an empty block body
def _is_empty_err_arm(block: ParsedBlock, arm: TreeSitterNode) -> bool:
    pattern = arm.child_by_field_name("pattern")
    body = arm.child_by_field_name("value")
    if pattern is None or body is None or body.type != RUST_DISCARD.empty_block_node:
        return False
    if body.named_children:
        return False
    constructor = next(iter(pattern.named_children), None)
    return (
        constructor is not None
        and constructor.type == RUST_ERR_ARM_NODES[2]
        and text_of(block, constructor).startswith(RUST_ERR_CONSTRUCTOR + "(")
    )


# [L2] Rust Lines Inside Test Items Or cfg(test) Spans
def _rust_test_lines(block: ParsedBlock) -> frozenset[int]:
    spans = [
        range(entry.start_line, entry.end_line + 1)
        for entry in block_functions(block)
        if is_test_item(block, entry)
    ]
    return block.cfg_test_lines.union(*spans)


# [L1] Go `_ = f()` / `_, _ = f()` assignments whose callee is evidenced to return an error
def _go_discards(block: ParsedBlock) -> list[TreeSitterNode]:
    error_fns = _go_error_fn_names(block)
    return [
        node
        for node in iter_nodes(block.root_node)
        if node.type in GO_DISCARD.statement_nodes and _is_go_discard(block, node, error_fns)
    ]


# [L2] Whether A Go assignment blanks every target and assigns one call known to return an error
def _is_go_discard(block: ParsedBlock, node: TreeSitterNode, error_fns: frozenset[str]) -> bool:
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left is None or right is None or len(right.named_children) != 1:
        return False
    blanks = [text_of(block, target) == GO_DISCARD.discard_name for target in left.named_children]
    call = right.named_children[0]
    if not blanks or not all(blanks) or call.type != "call_expression":
        return False
    name = _go_callee_name(block, call)
    return name in error_fns or name in GO_DISCARD.fallible_calls


# [L3] Final Name Of A Go Call: `f` of `f()`, `Remove` of `os.Remove()`
def _go_callee_name(block: ParsedBlock, call: TreeSitterNode) -> str:
    callee = call.child_by_field_name("function")
    if callee is None:
        return ""
    if callee.type == "selector_expression":
        field = callee.child_by_field_name("field")
        return text_of(block, field) if field is not None else ""
    return text_of(block, callee)


# [L2] Names Of Same-File Go Functions Whose Every Definition Ends its Result List With `error`
def _go_error_fn_names(block: ParsedBlock) -> frozenset[str]:
    verdicts: dict[str, set[bool]] = {}
    for node in iter_nodes(block.root_node):
        if node.type not in GO_FUNCTION_NODES:
            continue
        name = node.child_by_field_name("name")
        if name is not None:
            verdicts.setdefault(text_of(block, name), set()).add(_go_returns_error(block, node))
    return frozenset(name for name, kinds in verdicts.items() if kinds == {True})


# [L3] Whether A Go Function's Last Result Is `error`
def _go_returns_error(block: ParsedBlock, function: TreeSitterNode) -> bool:
    result = function.child_by_field_name("result")
    if result is None:
        return False
    if result.type != "parameter_list":
        return text_of(block, result) == GO_ERROR_TYPE
    entries = result.named_children
    if not entries:
        return False
    last = entries[-1].child_by_field_name("type") or entries[-1]
    return text_of(block, last) == GO_ERROR_TYPE


# [L1] Zig `<expr> catch {}` and `<expr> catch |_| {}`: an empty handler block swallows the error
def _zig_discards(block: ParsedBlock) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    for node in iter_nodes(block.root_node):
        if node.type not in ZIG_DISCARD.catch_nodes or not node.children:
            continue
        handler = node.children[-1]
        if handler.type == ZIG_DISCARD.empty_block_node and not handler.named_children:
            found.append(node)
    return found
