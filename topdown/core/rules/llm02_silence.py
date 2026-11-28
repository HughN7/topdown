"""Silent-handler predicates for LLM-02 (Python except, TS/JS catch, Swift catch blocks)."""

from __future__ import annotations

import re

from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.roles.fallbacks import LOOP_CONTROL_WORDS, SLEEP_GUARDS, SleepGuardRoles
from topdown.core.rules.canon03_walk import FUNCTION_LIKE, code_children, text_of
from topdown.core.ts_node import TreeSitterNode

BROAD_PY_TYPES = frozenset({"Exception", "BaseException"})
EMPTY_LITERALS = frozenset({'""', "''", "[]", "{}", "()"})
EMPTY_RETURN_TEXTS = frozenset({"null", "undefined", "nil", "None"})
CLEANUP_NAME = re.compile(
    r"_*(?:a?exit|del|deinit|drop|dispose|destroy|close|cleanup|clean_up|teardown|tear_down"
    r"|shutdown|finalize|release)(?:_|$)"
)
CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


# [L0] Whether A Python/TS/JS/Swift Handler Node Silently Swallows Errors
def is_silent_handler(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type in {"except_clause", "except_group_clause"}:
        return _is_silent_python(block, node)
    if node.type == "catch_clause":
        return _is_silent_body(block, node.child_by_field_name("body"))
    statements = next((kid for kid in node.named_children if kid.type == "statements"), None)
    return statements is None or _is_silent_body(block, statements)


# [L0] Handler Sitting Inside A Cleanup/Teardown Function (isolation guard)
def in_cleanup_scope(block: ParsedBlock, node: TreeSitterNode) -> bool:
    current = node.parent
    while current is not None and current.type not in FUNCTION_LIKE:
        current = current.parent
    if current is None:
        return False
    name = extract_node_name(current, block.source_bytes) or ""
    snake = CAMEL_BOUNDARY.sub("_", name).lower()
    return CLEANUP_NAME.match(snake) is not None


# [L0] Whether A Handler Guards A Try/Do Body That Is Only A Cancellation-Tolerant Sleep
def in_sleep_guard(block: ParsedBlock, catch_node: TreeSitterNode) -> bool:
    roles = SLEEP_GUARDS.get(block.spec.name)
    owner = catch_node.parent
    if roles is None or owner is None:
        return False
    body = next((kid for kid in owner.named_children if kid.type in roles.body_nodes), None)
    if body is None:
        return False
    kinds = {_statement_kind(block, statement, roles) for statement in code_children(block, body)}
    if "sleep" not in kinds or not kinds <= {"sleep", "control"}:
        return False
    return not roles.cancel_clauses or _names_cancellation(block, owner, roles.cancel_clauses)


# [L1] Classify One Guarded Statement As A Sleep, Trivial Loop Control, Or Anything Else. A guarded
# body is sleep-only when every statement is a sleep or control and at least one is a sleep.
def _statement_kind(block: ParsedBlock, statement: TreeSitterNode, roles: SleepGuardRoles) -> str:
    if _is_trivial_control(block, statement, roles):
        return "control"
    expression = _unwrap_statement(block, statement, roles)
    operand = _awaited_operand(block, expression, roles)
    if operand is None:
        return "other"
    call = (
        operand if operand.type in roles.call_nodes else _promise_timer_call(block, operand, roles)
    )
    return "sleep" if call is not None and _is_sleep_call(block, call, roles) else "other"


# [L2] The Expression Inside A Statement Wrapper (expression statement, Swift `try`), Else The Node
def _unwrap_statement(
    block: ParsedBlock, statement: TreeSitterNode, roles: SleepGuardRoles
) -> TreeSitterNode:
    if statement.type not in roles.statement_wrappers:
        return statement
    parts = code_children(block, statement)
    return parts[-1] if parts else statement


# [L2] Whether A Statement Is Trivial Loop Control: `break`/`continue` (optional label), or a bare
# `return` with no value
def _is_trivial_control(
    block: ParsedBlock, statement: TreeSitterNode, roles: SleepGuardRoles
) -> bool:
    if statement.type not in roles.loop_control_nodes:
        return False
    words = text_of(block, statement).rstrip(";").split()
    return bool(words) and (words[0] in LOOP_CONTROL_WORDS or words == ["return"])


# [L2] The Single Operand Of An AWAIT Expression, Or None
def _awaited_operand(
    block: ParsedBlock, expression: TreeSitterNode, roles: SleepGuardRoles
) -> TreeSitterNode | None:
    if expression.type not in roles.await_nodes:
        return None
    operands = code_children(block, expression)
    return operands[0] if len(operands) == 1 else None


# [L2] Whether A Call's Callee Text Is A SLEEP_CALL Name, Matched On A Dotted Segment Boundary
def _is_sleep_call(block: ParsedBlock, call: TreeSitterNode, roles: SleepGuardRoles) -> bool:
    callees = code_children(block, call)
    if not callees:
        return False
    name = text_of(block, callees[0]).replace("::", ".")
    return any(name == sleep or name.endswith("." + sleep) for sleep in roles.sleep_calls)


# [L2] The Sleep Call Of A Timer Promise: `new Promise(executor)` whose executor body is one call
def _promise_timer_call(
    block: ParsedBlock, expression: TreeSitterNode, roles: SleepGuardRoles
) -> TreeSitterNode | None:
    executor = _timer_executor(block, expression, roles)
    if executor is None:
        return None
    body = _executor_body(block, executor, roles)
    return body if body is not None and body.type in roles.call_nodes else None


# [L3] The Executor Function Of A `new Promise(executor)` Expression, Or None For Anything Else
def _timer_executor(
    block: ParsedBlock, expression: TreeSitterNode, roles: SleepGuardRoles
) -> TreeSitterNode | None:
    if expression.type not in roles.constructor_nodes:
        return None
    parts = code_children(block, expression)
    if len(parts) < 2 or parts[-1].type not in roles.argument_nodes:
        return None
    if text_of(block, parts[0]) not in roles.promise_constructors:
        return None
    executors = code_children(block, parts[-1])
    if len(executors) != 1 or executors[0].type not in roles.executor_nodes:
        return None
    return executors[0]


# [L3] The Body Of An Executor: Its Expression, Or The Expression Of A Single-Statement Block
def _executor_body(
    block: ParsedBlock, executor: TreeSitterNode, roles: SleepGuardRoles
) -> TreeSitterNode | None:
    body = executor.child_by_field_name("body")
    if body is None or body.type not in roles.body_nodes:
        return body
    statements = code_children(block, body)
    if len(statements) != 1 or statements[0].type not in roles.statement_wrappers:
        return None
    inner = code_children(block, statements[0])
    return inner[-1] if inner else None


# [L1] Whether An Explicit Clause On The Same Try Catches A Required Cancellation Type
def _names_cancellation(
    block: ParsedBlock, owner: TreeSitterNode, required: frozenset[str]
) -> bool:
    return any(
        bool(_clause_names(block, kid) & required)
        for kid in code_children(block, owner)
        if kid.type.endswith("clause")
    )


# [L2] Exception Type Names In An except Clause Head, With Parens, Tuples And `as` Removed
def _clause_names(block: ParsedBlock, clause: TreeSitterNode) -> frozenset[str]:
    heads = [kid for kid in code_children(block, clause) if kid.type != "block"]
    if not heads:
        return frozenset()
    raw = text_of(block, heads[0]).strip().strip("()")
    return frozenset(part.split(" as ")[0].strip() for part in raw.split(","))


# [L1] Python Broad Handler Whose Body Is `pass` Or An Empty Return
def _is_silent_python(block: ParsedBlock, clause: TreeSitterNode) -> bool:
    kids = code_children(block, clause)
    if not kids or kids[-1].type != "block":
        return False
    caught = kids[:-1]
    if caught and not _is_broad_python(block, caught[0]):
        return False
    return _is_silent_body(block, kids[-1])


# [L2] Body With No Statements Or One Statement That Quietly Gives Up
def _is_silent_body(block: ParsedBlock, body: TreeSitterNode | None) -> bool:
    if body is None:
        return False
    statements = code_children(block, body)
    if not statements:
        return True
    if len(statements) != 1:
        return False
    return statements[0].type == "pass_statement" or _is_empty_return(block, statements[0])


# [L3] Bare, Exception, Or BaseException Handler Type (with optional `as` alias)
def _is_broad_python(block: ParsedBlock, caught: TreeSitterNode) -> bool:
    target = caught.named_children[0] if caught.type == "as_pattern" else caught
    return target.type == "identifier" and text_of(block, target) in BROAD_PY_TYPES


# [L3] `return`, `return None/null/undefined/nil`, or an empty literal return
def _is_empty_return(block: ParsedBlock, statement: TreeSitterNode) -> bool:
    if statement.type not in {"return_statement", "control_transfer_statement"}:
        return False
    text = text_of(block, statement).strip().rstrip(";").strip()
    if not text.startswith("return"):
        return False
    value = text.removeprefix("return").strip()
    return not value or value in EMPTY_RETURN_TEXTS or value in EMPTY_LITERALS
