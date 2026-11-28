"""Result-versus-Option predicates for LLM-02/default-fallback (Rust receivers, Swift `try?`)."""

from __future__ import annotations

from topdown.core.models import ParsedBlock
from topdown.core.roles.fallbacks import (
    RUST_RESULT_CALLS,
    RUST_RESULT_PATHS,
    RUST_RESULT_TO_OPTION,
    TRY_OPTIONAL,
)
from topdown.core.rules.canon03_walk import iter_nodes, text_of
from topdown.core.ts_node import TreeSitterNode


# [L0] Whether A Rust `.unwrap_or*()` Receiver Is Syntactically A Result, Never An Option
def rust_receiver_is_result(
    block: ParsedBlock, receiver: TreeSitterNode | None, result_fns: frozenset[str]
) -> bool:
    if receiver is None or receiver.type != "call_expression":
        return False
    callee = _rust_callee(receiver)
    if callee is None:
        return False
    name = _callee_name(block, callee)
    if callee.type == "field_expression" and name == RUST_RESULT_TO_OPTION:
        return True
    return name in RUST_RESULT_CALLS or name in result_fns or _is_result_path(block, callee)


# [L0] Names Of Functions In This File Whose Every Definition Returns A Result
def rust_result_fn_names(block: ParsedBlock) -> frozenset[str]:
    verdicts: dict[str, set[bool]] = {}
    for node in iter_nodes(block.root_node):
        name_node = node.child_by_field_name("name") if node.type == "function_item" else None
        if name_node is not None:
            verdicts.setdefault(text_of(block, name_node), set()).add(_returns_result(block, node))
    return frozenset(name for name, kinds in verdicts.items() if kinds == {True})


# [L0] Whether A Swift `try?` Swallows Its Error: The Optional Is Discarded Or Defaulted By `??`
def swift_try_swallows(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    if not _is_optional_try(block, expression):
        return False
    outer = _outermost_wrapper(expression)
    return _is_discarded(block, outer) or _is_defaulted(outer)


# [L1] Callee Node Of A Rust Call, With Turbofish Wrappers (`f::<T>`) Removed
def _rust_callee(call: TreeSitterNode) -> TreeSitterNode | None:
    callee = call.child_by_field_name("function")
    while callee is not None and callee.type == "generic_function":
        callee = callee.child_by_field_name("function")
    return callee


# [L1] Method Name, Final Path Segment, Or Identifier Of A Rust Callee
def _callee_name(block: ParsedBlock, callee: TreeSitterNode) -> str | None:
    if callee.type == "field_expression":
        field = callee.child_by_field_name("field")
    elif callee.type == "scoped_identifier":
        field = callee.child_by_field_name("name")
    elif callee.type == "identifier":
        return text_of(block, callee)
    else:
        return None
    return text_of(block, field) if field is not None else None


# [L1] Qualified Rust Path Call Whose Dotted Path Ends With A RUST_RESULT_PATHS Entry
def _is_result_path(block: ParsedBlock, callee: TreeSitterNode) -> bool:
    if callee.type != "scoped_identifier":
        return False
    dotted = text_of(block, callee).replace("::", ".")
    return any(dotted == path or dotted.endswith("." + path) for path in RUST_RESULT_PATHS)


# [L1] Whether A Function Declares a `Result` Return Type, Including `io::Result`-Style Aliases
def _returns_result(block: ParsedBlock, function: TreeSitterNode) -> bool:
    returned = function.child_by_field_name("return_type")
    if returned is None:
        return False
    head = text_of(block, returned).split("<", 1)[0].strip()
    return head == "Result" or head.endswith("::Result")


# [L1] Whether An Expression Is A Swift `try?` (the operator token, not plain `try`)
def _is_optional_try(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    if expression.type != TRY_OPTIONAL.expression_node:
        return False
    return any(
        kid.type == TRY_OPTIONAL.operator_node and text_of(block, kid) == TRY_OPTIONAL.operator_text
        for kid in expression.children
    )


# [L1] The Outermost Parenthesised Wrapper Around An Expression, So `(try? x) ?? d` Is Seen
def _outermost_wrapper(expression: TreeSitterNode) -> TreeSitterNode:
    outer = expression
    while (
        outer.parent is not None
        and outer.parent.type in TRY_OPTIONAL.wrapper_nodes
        and len(outer.parent.named_children) == 1
    ):
        outer = outer.parent
    return outer


# [L1] Discarded Value: An Expression Statement, Or The Value Assigned To `_` (`_ =`, `let _ =`)
def _is_discarded(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    parent = expression.parent
    if parent is None:
        return False
    siblings = list(parent.children)
    index = next((pos for pos, kid in enumerate(siblings) if _same_span(kid, expression)), -1)
    if index < 0:
        return False
    if index >= 1 and siblings[index - 1].type == TRY_OPTIONAL.assign_node:
        return index >= 2 and text_of(block, siblings[index - 2]) == TRY_OPTIONAL.discard_text
    return parent.type in TRY_OPTIONAL.statement_nodes


# [L1] Defaulted Value: The Left Operand Of A Swift `??`
def _is_defaulted(expression: TreeSitterNode) -> bool:
    owner = expression.parent
    if owner is None or owner.type != TRY_OPTIONAL.default_node or not owner.named_children:
        return False
    return _same_span(owner.named_children[0], expression)


# [L2] Two Nodes Are The Same Tree-Sitter Node (same type over the same byte span)
def _same_span(left: TreeSitterNode, right: TreeSitterNode) -> bool:
    return (
        left.type == right.type
        and left.start_byte == right.start_byte
        and left.end_byte == right.end_byte
    )
