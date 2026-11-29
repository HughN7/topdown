"""LLM-02/discarded-error: a fallible result thrown away (Rust, Go, Zig), via DISCARDED_RESULT."""

from __future__ import annotations

from collections.abc import Callable, Iterator

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec
from topdown.core.roles.discards import (
    DEFER_NODES,
    HANDLER_BLOCK_NODES,
    HANDLER_NODES,
    PAYLOAD_NODES,
    RETURN_NODES,
    TRAIT_IMPL_NODES,
    callee_receiver_and_method,
    is_channel_send,
    is_cleanup_function,
    is_cleanup_trait,
    is_dropped_entity_call,
    is_intent_comment,
    is_metric_record,
    is_nudge,
    is_stream_method,
    is_stream_write,
    node_text,
)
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
    candidates = [node for node in finder(block) if line_of(node) not in skipped]
    intent_lines = _intent_lines(block) if candidates else frozenset()
    found = tuple(
        violation_at(
            block,
            line_of(node),
            DISCARD_SPEC,
            message=DISCARD_MESSAGE,
            confidence="review-candidate",
        )
        for node in candidates
        if not _is_idiomatic_discard(block, node, intent_lines)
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


# [L1] Whether A Discard Is Idiomatic: its failure is intended, so dropping it loses nothing
def _is_idiomatic_discard(
    block: ParsedBlock, node: TreeSitterNode, intent_lines: frozenset[int]
) -> bool:
    if _covered_by_intent(line_of(node), intent_lines):
        return True
    if _in_cleanup_scope(block, node) or _in_returning_handler(block, node):
        return True
    return _is_idiomatic_call(block, node)


# [L2] Whether The Call A Discard Throws Away Is A Channel Send, Metric Record, Dropped-Entity
# `.ok()`, Nudge, Or Stream Write Whose Failure Is Not A Lost Result
def _is_idiomatic_call(block: ParsedBlock, node: TreeSitterNode) -> bool:
    call, ok_form = _discarded_call(block, node)
    if call is None or call.type != "call_expression":
        return False
    language = block.spec.name
    receiver, method = callee_receiver_and_method(call, language)
    receiver_text = node_text(receiver)
    if is_channel_send(method, language) or is_dropped_entity_call(method, language, ok_form):
        return True
    if is_metric_record(method, receiver_text, language) or is_nudge(method, language):
        return True
    if not is_stream_method(method, language):
        return False
    function = next(
        (ancestor for ancestor in _ancestors(node) if ancestor.type in block.spec.function_nodes),
        None,
    )
    function_text = text_of(block, function) if function is not None else ""
    return is_stream_write(method, receiver_text, function_text, language)


# [L3] The Call A Discard Throws Away, And Whether It Sits Under A Rust `.ok()` (Err dropped)
def _discarded_call(block: ParsedBlock, node: TreeSitterNode) -> tuple[TreeSitterNode | None, bool]:
    if node.type == "expression_statement":
        ok_call = next(iter(code_children(block, node)), None)
        callee = ok_call.child_by_field_name("function") if ok_call is not None else None
        return (callee.child_by_field_name("value") if callee is not None else None), True
    if node.type in RUST_DISCARD.statement_nodes:
        return node.child_by_field_name("value"), False
    if node.type in GO_DISCARD.statement_nodes:
        right = node.child_by_field_name("right")
        return next(iter(right.named_children), None) if right is not None else None, False
    if node.type in ZIG_DISCARD.catch_nodes:
        return next(iter(node.children), None), False
    return None, False


# [L2] Whether A Discard Sits In Teardown: a defer or errdefer body, a `Drop` impl, or a function
# named drop, deinit, cleanup, shutdown or close. No caller can act on a failure while releasing.
def _in_cleanup_scope(block: ParsedBlock, node: TreeSitterNode) -> bool:
    language = block.spec.name
    defer_types = DEFER_NODES.get(language, frozenset())
    impl_types = TRAIT_IMPL_NODES.get(language, frozenset())
    function: TreeSitterNode | None = None
    for ancestor in _ancestors(node):
        if ancestor.type in defer_types:
            return True
        if ancestor.type in impl_types and is_cleanup_trait(_named_text(block, ancestor, "trait")):
            return True
        if function is None and ancestor.type in block.spec.function_nodes:
            function = ancestor
    return function is not None and is_cleanup_function(_named_text(block, function, "name"))


# [L2] Whether A Zig Discard Sits In A Catch Handler That Returns Its Own Payload, Ahead Of The
# Return. A secondary failure lost there never reaches the caller, which gets the primary error.
def _in_returning_handler(block: ParsedBlock, node: TreeSitterNode) -> bool:
    language = block.spec.name
    handler_types = HANDLER_NODES.get(language, frozenset())
    block_type = HANDLER_BLOCK_NODES.get(language)
    for ancestor in _ancestors(node):
        catch = ancestor.parent
        if ancestor.type != block_type or catch is None or catch.type not in handler_types:
            continue
        if _returns_payload(block, catch, ancestor):
            return True
    return False


# [L3] Whether A Catch Handler's Last Statement Returns The Handler's Own Payload (`return err;`)
def _returns_payload(
    block: ParsedBlock, catch: TreeSitterNode, catch_block: TreeSitterNode
) -> bool:
    language = block.spec.name
    payload = next(
        (kid for kid in catch.named_children if kid.type == PAYLOAD_NODES.get(language)), None
    )
    statements = catch_block.named_children
    if payload is None or not statements:
        return False
    last = statements[-1]
    if last.type == "expression_statement" and len(last.named_children) == 1:
        last = last.named_children[0]
    name = text_of(block, payload).strip("|").strip()
    return (
        last.type == RETURN_NODES.get(language)
        and text_of(block, last).rstrip(";").strip() == f"return {name}"
    )


# [L1] Lines Holding A Comment That States Intent (the R10b wording and stoplist)
def _intent_lines(block: ParsedBlock) -> frozenset[int]:
    return frozenset(
        line_of(kid)
        for kid in iter_nodes(block.root_node)
        if kid.type in block.spec.comment_nodes and is_intent_comment(text_of(block, kid))
    )


# [L2] Whether A Discard's Line, Or The Line Before It, Carries An Intent Comment
def _covered_by_intent(line: int, intent_lines: frozenset[int]) -> bool:
    return line in intent_lines or line - 1 in intent_lines


# [L3] Ancestors Of A Node, Nearest First
def _ancestors(node: TreeSitterNode) -> Iterator[TreeSitterNode]:
    current = node.parent
    while current is not None:
        yield current
        current = current.parent


# [L3] Source Text Of A Named Field Child, Or Empty When The Field Is Absent
def _named_text(block: ParsedBlock, node: TreeSitterNode, field: str) -> str:
    child = node.child_by_field_name(field)
    return text_of(block, child) if child is not None else ""
