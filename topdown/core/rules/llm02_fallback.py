"""Result-versus-Option predicates for LLM-02/default-fallback (Rust receivers, Swift `try?`)."""

from __future__ import annotations

import re

from topdown.core.models import ParsedBlock
from topdown.core.roles.fallbacks import (
    RUST_CLOSURE_NODES,
    RUST_DROPPED_ENTITY_METHODS,
    RUST_ENV_VAR_PATHS,
    RUST_RESULT_ADAPTERS,
    RUST_RESULT_CALLS,
    RUST_RESULT_PATHS,
    RUST_RESULT_TO_OPTION,
    RUST_SATURATING_CONVERSIONS,
    RUST_SATURATING_METHOD,
    TRY_OPTIONAL,
)
from topdown.core.rules.canon03_walk import code_children, iter_nodes, text_of
from topdown.core.rules.llm02_silence import wraps_sleep_call
from topdown.core.ts_node import TreeSitterNode

# Rust function definitions and bare trait signatures, both declaring a name and a return type
RUST_FN_NODES = frozenset({"function_item", "function_signature_item"})
RUST_AWAIT_NODE = "await_expression"
RUST_LET_NODE = "let_declaration"
RUST_FUNCTION_NODE = "function_item"
# A saturation bound: a bare identifier or path operand whose final segment is SCREAMING_CASE
RUST_CONST_OPERAND_NODES = frozenset({"identifier", "scoped_identifier"})
RUST_CONST_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
# Swift task starters: `Task { }` and `Task.detached { }` (the last member name is `detached`)
TASK_CLOSURE_CALLS = frozenset({"Task", "detached"})
SWIFT_ASSIGNMENT_NODE = "assignment"


# [L0] Whether A Rust `.unwrap_or*()` Receiver Is Syntactically A Result, Never An Option
def rust_receiver_is_result(
    block: ParsedBlock,
    receiver: TreeSitterNode | None,
    result_fns: frozenset[str],
    vetoed_fns: frozenset[str],
) -> bool:
    if _in_dropped_entity_chain(block, receiver):
        return False
    source = _look_through(block, receiver)
    if source is not None and source.type == "identifier":
        return _bound_to_result(block, source, result_fns, vetoed_fns)
    return _is_result_call(block, source, result_fns, vetoed_fns)


# [L0] Names Of Functions In This File Whose Every Definition Returns A Result
def rust_result_fn_names(block: ParsedBlock) -> frozenset[str]:
    verdicts = _fn_verdicts(block)
    return frozenset(name for name, kinds in verdicts.items() if kinds == {True})


# [L0] Names Of Functions In This File With At Least One Definition That Does Not Return A Result
def rust_non_result_fn_names(block: ParsedBlock) -> frozenset[str]:
    verdicts = _fn_verdicts(block)
    return frozenset(name for name, kinds in verdicts.items() if False in kinds)


# [L0] Whether A Rust `.unwrap_or(CONST)` Clamps A `try_from`/`try_into` Conversion To A Bound
def rust_saturating_fallback(block: ParsedBlock, field: TreeSitterNode) -> bool:
    owner = field.parent
    call = owner.parent if owner is not None else None
    if owner is None or call is None or call.type != "call_expression":
        return False
    if text_of(block, field) != RUST_SATURATING_METHOD or not _is_const_operand(block, call):
        return False
    source = _look_through(block, owner.child_by_field_name("value"))
    if source is None or source.type != "call_expression":
        return False
    callee = _rust_callee(source)
    return callee is not None and _callee_name(block, callee) in RUST_SATURATING_CONVERSIONS


# [L0] Whether A Swift `try?` Swallows Its Error: The Optional Is Discarded Or Defaulted By `??`.
# A decoder default in `init(from:)` and a discarded awaited task value are intended, not masked.
def swift_try_swallows(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    if not _is_optional_try(block, expression) or wraps_sleep_call(block, expression):
        return False
    outer = _outermost_wrapper(expression)
    if _is_decoder_default(block, expression, outer):
        return False
    siblings, index = _position_in_parent(outer)
    if _is_discard_assignment(block, siblings, index) and _awaits_value_member(block, expression):
        return False
    return _is_discarded(block, outer) or _is_defaulted(outer)


# [L1] Whether `(try? container.decode(..)) ?? <literal>` sits in `init(from decoder:)`: a decoder
# that lacks the key falls back to a literal default by design
def _is_decoder_default(
    block: ParsedBlock, expression: TreeSitterNode, outer: TreeSitterNode
) -> bool:
    owner = outer.parent
    if owner is None or owner.type != TRY_OPTIONAL.default_node:
        return False
    operands = owner.named_children
    if len(operands) != 2 or not _same_span(operands[0], outer):
        return False
    return (
        _is_literal_default(block, operands[1])
        and _is_decode_call(block, expression)
        and _in_decoder_init(block, expression)
    )


# [L2] Whether A `??` Right Operand Is A Literal Default: a literal, an implicit member, or a number
def _is_literal_default(block: ParsedBlock, operand: TreeSitterNode) -> bool:
    if operand.type in TRY_OPTIONAL.default_literal_nodes:
        return True
    return operand.type == TRY_OPTIONAL.prefix_node and (
        TRY_OPTIONAL.default_prefix_text.fullmatch(text_of(block, operand).strip()) is not None
    )


# [L2] Whether A Swift `try` Expression Wraps A Call To A `decode` Member (`container.decode(..)`)
def _is_decode_call(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    if expression.type != TRY_OPTIONAL.expression_node:
        return False
    operands = [
        kid for kid in code_children(block, expression) if kid.type != TRY_OPTIONAL.operator_node
    ]
    if len(operands) != 1 or operands[0].type != TRY_OPTIONAL.call_node:
        return False
    parts = code_children(block, operands[0])
    callee = parts[0] if parts else None
    return (
        callee is not None
        and callee.type == TRY_OPTIONAL.navigation_node
        and _navigation_suffix_name(block, callee) == TRY_OPTIONAL.decode_member
    )


# [L2] Whether A Node Sits In A Decoder `init(from:)` Declaration, Not Inside A Nested Function
def _in_decoder_init(block: ParsedBlock, node: TreeSitterNode) -> bool:
    current = node.parent
    while current is not None and current.type not in {
        TRY_OPTIONAL.init_node,
        TRY_OPTIONAL.function_node,
    }:
        current = current.parent
    if current is None or current.type != TRY_OPTIONAL.init_node:
        return False
    header = text_of(block, current).split("{", 1)[0]
    return TRY_OPTIONAL.decoder_init_header.search(header) is not None


# [L2] Whether An Expression Is `await <x>.value` (the awaited member of a finished task)
def _awaits_value_member(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    awaited = [
        kid for kid in code_children(block, expression) if kid.type == TRY_OPTIONAL.await_node
    ]
    if len(awaited) != 1:
        return False
    operands = code_children(block, awaited[0])
    if len(operands) != 1 or operands[0].type != TRY_OPTIONAL.navigation_node:
        return False
    return _navigation_suffix_name(block, operands[0]) == TRY_OPTIONAL.awaited_member


# [L1] Whether Every `let` Of This Local Name In The Enclosing Function Is Initialised By A Result
# Call. One level only: the initializer is judged directly, never through another variable.
def _bound_to_result(
    block: ParsedBlock,
    variable: TreeSitterNode,
    result_fns: frozenset[str],
    vetoed_fns: frozenset[str],
) -> bool:
    function = _enclosing_function(variable)
    if function is None:
        return False
    name = text_of(block, variable)
    bindings = [
        node
        for node in iter_nodes(function)
        if node.type == RUST_LET_NODE and _bound_name(block, node) == name
    ]
    return bool(bindings) and all(
        _is_result_call(
            block,
            _look_through(block, binding.child_by_field_name("value")),
            result_fns,
            vetoed_fns,
        )
        for binding in bindings
    )


# [L2] Receiver After Looking Through `.await` And Result-Preserving Adapters To The Value Inside
def _look_through(block: ParsedBlock, receiver: TreeSitterNode | None) -> TreeSitterNode | None:
    current = receiver
    while current is not None:
        if current.type == RUST_AWAIT_NODE:
            kids = current.named_children
            current = kids[0] if kids else None
            continue
        callee = _rust_callee(current) if current.type == "call_expression" else None
        if callee is None or callee.type != "field_expression":
            return current
        if _callee_name(block, callee) not in RUST_RESULT_ADAPTERS:
            return current
        current = callee.child_by_field_name("value")
    return None


# [L1] Whether A Receiver Chain Calls A Dropped-Entity Method Anywhere In It. Only method receivers
# are followed, so `handle.update(..).ok()` (the receiver of `.unwrap_or_default()`) is exempt.
def _in_dropped_entity_chain(block: ParsedBlock, receiver: TreeSitterNode | None) -> bool:
    current = receiver
    while current is not None:
        if current.type == RUST_AWAIT_NODE:
            kids = current.named_children
            current = kids[0] if kids else None
            continue
        callee = _rust_callee(current) if current.type == "call_expression" else None
        if callee is None or callee.type != "field_expression":
            return False
        if _is_dropped_entity_call(current, _callee_name(block, callee)):
            return True
        current = callee.child_by_field_name("value")
    return False


# [L2] Whether A Call Is A Result Producer: `.ok()`, a Result function or path, or a Result method
# name that no in-file non-Result definition of the same name vetoes. A dropped-entity method
# (`handle.update(..)`) and an `env::var(..).ok()` chain are not masked failures, so they are not.
def _is_result_call(
    block: ParsedBlock,
    expression: TreeSitterNode | None,
    result_fns: frozenset[str],
    vetoed_fns: frozenset[str],
) -> bool:
    if expression is None or expression.type != "call_expression":
        return False
    callee = _rust_callee(expression)
    if callee is None:
        return False
    name = _callee_name(block, callee)
    if callee.type == "field_expression":
        if _is_dropped_entity_call(expression, name):
            return False
        if name == RUST_RESULT_TO_OPTION:
            # A missing environment variable is the default case, so `env::var(..).ok()` is exempt
            source = callee.child_by_field_name("value")
            inner = (
                _rust_callee(source)
                if source is not None and source.type == "call_expression"
                else None
            )
            return not _is_result_path(block, inner, RUST_ENV_VAR_PATHS)
    if name in result_fns or _is_result_path(block, callee):
        return True
    return name in RUST_RESULT_CALLS and name not in vetoed_fns


# [L3] The Nearest Enclosing Rust `fn` Item Of A Node, Or None At Module Level
def _enclosing_function(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type != RUST_FUNCTION_NODE:
        current = current.parent
    return current


# [L3] The Single Name A `let` Pattern Binds, With `mut` Removed; Empty When It Has No Pattern
def _bound_name(block: ParsedBlock, binding: TreeSitterNode) -> str:
    pattern = binding.child_by_field_name("pattern")
    if pattern is None:
        return ""
    return text_of(block, pattern).removeprefix("mut ").strip()


# [L2] Whether A Call's Only Argument Names A Constant Bound: `MAX`, `u64::MIN`, `LIMIT`
def _is_const_operand(block: ParsedBlock, call: TreeSitterNode) -> bool:
    arguments = call.child_by_field_name("arguments")
    operands = code_children(block, arguments) if arguments is not None else []
    if len(operands) != 1 or operands[0].type not in RUST_CONST_OPERAND_NODES:
        return False
    last_segment = text_of(block, operands[0]).rsplit("::", 1)[-1]
    return RUST_CONST_NAME.fullmatch(last_segment) is not None


# [L3] Whether A Method Call Is The gpui dropped-entity shape: a dropped-entity method `name` AND a
# closure argument (`handle.update(cx, |..| ..)`). A bare `db.update(row)` is an ordinary call.
def _is_dropped_entity_call(call: TreeSitterNode, name: str | None) -> bool:
    if name not in RUST_DROPPED_ENTITY_METHODS:
        return False
    arguments = call.child_by_field_name("arguments")
    return arguments is not None and any(
        kid.type in RUST_CLOSURE_NODES for kid in arguments.named_children
    )


# [L3] Callee Node Of A Rust Call, With Turbofish Wrappers (`f::<T>`) Removed
def _rust_callee(call: TreeSitterNode) -> TreeSitterNode | None:
    callee = call.child_by_field_name("function")
    while callee is not None and callee.type == "generic_function":
        callee = callee.child_by_field_name("function")
    return callee


# [L3] Method Name, Final Path Segment, Or Identifier Of A Rust Callee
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


# [L3] Qualified Rust Path Call Whose Dotted Path Equals Or Ends With One Of `paths`
# (RUST_RESULT_PATHS by default; RUST_ENV_VAR_PATHS for the env-var `.ok()` exemption)
def _is_result_path(
    block: ParsedBlock, callee: TreeSitterNode | None, paths: frozenset[str] = RUST_RESULT_PATHS
) -> bool:
    if callee is None or callee.type != "scoped_identifier":
        return False
    dotted = text_of(block, callee).replace("::", ".")
    return any(dotted == path or dotted.endswith("." + path) for path in paths)


# [L1] Per Function Name In This File, The Set Of Definition Verdicts (True: returns a Result)
def _fn_verdicts(block: ParsedBlock) -> dict[str, set[bool]]:
    verdicts: dict[str, set[bool]] = {}
    for node in iter_nodes(block.root_node):
        name_node = node.child_by_field_name("name") if node.type in RUST_FN_NODES else None
        if name_node is not None:
            verdicts.setdefault(text_of(block, name_node), set()).add(_returns_result(block, node))
    return verdicts


# [L2] Whether A Function Declares a `Result` Return Type, Including `io::Result`-Style Aliases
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


# [L1] Discarded Value: An Expression Statement that is not a returned value, or the value
# assigned to `_` (`_ =`, `let _ =`)
def _is_discarded(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    parent = expression.parent
    siblings, index = _position_in_parent(expression)
    if parent is None or index < 0:
        return False
    if index >= 1 and siblings[index - 1].type == TRY_OPTIONAL.assign_node:
        return _is_discard_assignment(block, siblings, index)
    if parent.type not in TRY_OPTIONAL.statement_nodes:
        return False
    closure = parent.parent
    if closure is not None and closure.type == TRY_OPTIONAL.closure_node:
        return _closure_value_dropped(block, parent)
    return not _is_implicit_return(block, parent)


# [L2] Whether The Expression At `index` Is The Value Of A `_ = ` Assignment (`let _ =` too)
def _is_discard_assignment(block: ParsedBlock, siblings: list[TreeSitterNode], index: int) -> bool:
    if index < 2 or siblings[index - 1].type != TRY_OPTIONAL.assign_node:
        return False
    return text_of(block, siblings[index - 2]) == TRY_OPTIONAL.discard_text


# [L2] The Parent's Children, And The Index Of An Expression Among Them (-1 when absent)
def _position_in_parent(expression: TreeSitterNode) -> tuple[list[TreeSitterNode], int]:
    parent = expression.parent
    if parent is None:
        return [], -1
    siblings = list(parent.children)
    index = next((pos for pos, kid in enumerate(siblings) if _same_span(kid, expression)), -1)
    return siblings, index


# [L2] Whether A Body's Lone Statement Is Its Implicit Return Value: a computed property or getter,
# or a function body whose declaration has a `->` return clause (closures: `_closure_value_dropped`)
def _is_implicit_return(block: ParsedBlock, statements: TreeSitterNode) -> bool:
    if len(code_children(block, statements)) != 1:
        return False
    owner = statements.parent
    if owner is None:
        return False
    if owner.type == TRY_OPTIONAL.function_body_node:
        return _declares_return_clause(owner.parent)
    return owner.type in TRY_OPTIONAL.implicit_return_owners


# [L2] Whether A Closure Body's Lone Expression Is Thrown Away: a multi-statement body always is, a
# `forEach` body discards it, and a `Task { }` body hands it to the Task handle (kept when bound)
def _closure_value_dropped(block: ParsedBlock, statements: TreeSitterNode) -> bool:
    if len(code_children(block, statements)) != 1:
        return True
    closure = statements.parent
    call = _closure_call_node(closure) if closure is not None else None
    if call is None:
        return False
    name = _closure_call_name(block, call)
    if name in TRY_OPTIONAL.discarding_closure_calls:
        return True
    return name in TASK_CLOSURE_CALLS and _task_call_dropped(block, call)


# [L3] Whether A Task Call's Handle Is Thrown Away: a bare statement, or the value of `_ =`, that no
# `-> T` function returns. A bound, reassigned, returned or awaited handle is kept.
def _task_call_dropped(block: ParsedBlock, call: TreeSitterNode) -> bool:
    owner = call.parent
    if owner is None:
        return False
    if owner.type == SWIFT_ASSIGNMENT_NODE:
        return (
            bool(owner.children) and text_of(block, owner.children[0]) == TRY_OPTIONAL.discard_text
        )
    if owner.type not in TRY_OPTIONAL.statement_nodes:
        return False
    body = owner.parent
    function = (
        body.parent if body is not None and body.type == TRY_OPTIONAL.function_body_node else None
    )
    returns_value = function is not None and any(
        kid.type == TRY_OPTIONAL.return_arrow for kid in function.children
    )
    return not (returns_value and len(code_children(block, owner)) == 1)


# [L3] Whether A Swift function declaration node has a `->` return clause
def _declares_return_clause(function: TreeSitterNode | None) -> bool:
    if function is None or function.type != TRY_OPTIONAL.function_node:
        return False
    return any(kid.type == TRY_OPTIONAL.return_arrow for kid in function.children)


# [L3] The Call Expression A Closure Is Passed To (`xs.forEach { }`, `Task { }`), Or None When The
# Closure Is Not A Call Argument
def _closure_call_node(closure: TreeSitterNode) -> TreeSitterNode | None:
    current = closure.parent
    while current is not None and current.type in TRY_OPTIONAL.closure_wrapper_nodes:
        current = current.parent
    if current is None or current.type != TRY_OPTIONAL.call_node:
        return None
    return current


# [L3] Name Of The Call A Closure Is Passed To (`forEach` for `xs.forEach { }`, `Task` for
# `Task { }`), Or Empty When The Callee Is Neither A Name Nor A Member Access
def _closure_call_name(block: ParsedBlock, call: TreeSitterNode) -> str:
    kids = code_children(block, call)
    callee = kids[0] if kids else None
    if callee is None:
        return ""
    if callee.type == TRY_OPTIONAL.callee_identifier_node:
        return text_of(block, callee)
    if callee.type != TRY_OPTIONAL.navigation_node:
        return ""
    suffixes = [
        kid
        for kid in code_children(block, callee)
        if kid.type == TRY_OPTIONAL.navigation_suffix_node
    ]
    return text_of(block, suffixes[-1]).removeprefix(".").strip() if suffixes else ""


# [L3] The Last Member Name Of A Swift Navigation Expression (`a.b.decode` gives `decode`), or ""
def _navigation_suffix_name(block: ParsedBlock, navigation: TreeSitterNode) -> str:
    suffixes = [
        kid
        for kid in code_children(block, navigation)
        if kid.type == TRY_OPTIONAL.navigation_suffix_node
    ]
    return text_of(block, suffixes[-1]).removeprefix(".").strip() if suffixes else ""


# [L1] Defaulted Value: The Left Operand Of A Swift `??`
def _is_defaulted(expression: TreeSitterNode) -> bool:
    owner = expression.parent
    if owner is None or owner.type != TRY_OPTIONAL.default_node or not owner.named_children:
        return False
    return _same_span(owner.named_children[0], expression)


# [L3] Two Nodes Are The Same Tree-Sitter Node (same type over the same byte span)
def _same_span(left: TreeSitterNode, right: TreeSitterNode) -> bool:
    return (
        left.type == right.type
        and left.start_byte == right.start_byte
        and left.end_byte == right.end_byte
    )
