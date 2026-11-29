"""Silent-handler predicates for LLM-02 (Python except, TS/JS catch, Swift catch blocks)."""

from __future__ import annotations

import re

from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.roles.fallbacks import (
    CLEANUP_CALLS,
    INTENT_STOPLIST,
    LOOP_CONTROL_WORDS,
    MIN_INTENT_WORDS,
    SENTINEL_RETURNS,
    SLEEP_GUARDS,
    SWIFT_CATCH_ALL_TYPES,
    TEST_FAIL_CALLS,
    SleepGuardRoles,
)
from topdown.core.rules.canon03_walk import FUNCTION_LIKE, code_children, iter_nodes, text_of
from topdown.core.ts_node import TreeSitterNode

BROAD_PY_TYPES = frozenset({"Exception", "BaseException"})
# Returned text that is a quiet give-up rather than a typed default: a bare return, `""`, `''`, `()`
EMPTY_RETURN_VALUES = frozenset({"", '""', "''", "()"})
CLOSING_GAP = re.compile(r"[\s}]*")
CLEANUP_NAME = re.compile(
    r"_*(?:a?exit|del|deinit|drop|dispose|destroy|close|cleanup|clean_up|teardown|tear_down"
    r"|shutdown|finalize|release)(?:_|$)"
)
CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
WORD_PATTERN = re.compile(r"[a-z]+(?:-[a-z]+)*")


# [L0] How A Python/TS/JS/Swift Handler Silently Swallows Errors: "empty" (no statement, `pass`,
# or a bare/empty-literal return), "sentinel" (only `return <typed default>`), or None when not
# silent. An intent comment inside the handler, or directly before its keyword, makes it not silent
# (R10b).
# A specific error-type handler (Swift `catch is X`) is never silent.
def silent_handler_kind(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    if _has_intent_comment(block, node) or _has_intent_comment_before(block, node):
        return None
    if node.type in {"except_clause", "except_group_clause"}:
        return _silent_python_kind(block, node)
    if node.type == "catch_clause":
        return _silent_body_kind(block, node.child_by_field_name("body"))
    if _is_specific_swift_catch(block, node):
        return None
    statements = next((kid for kid in node.named_children if kid.type == "statements"), None)
    return "empty" if statements is None else _silent_body_kind(block, statements)


# [L0] Whether A Handler's Try/Do Body Is Exactly One Cleanup Call (a best-effort cleanup)
def in_single_cleanup_try(block: ParsedBlock, catch_node: TreeSitterNode) -> bool:
    guarded = _guarded_body(block, catch_node)
    if guarded is None:
        return False
    roles, _owner, body = guarded
    statements = code_children(block, body)
    return len(statements) == 1 and _is_cleanup_statement(block, statements[0], roles)


# [L1] Whether A Statement Is One Cleanup Call, Possibly awaited or wrapped in a Swift `try`
def _is_cleanup_statement(
    block: ParsedBlock, statement: TreeSitterNode, roles: SleepGuardRoles
) -> bool:
    expression = _unwrap_statement(block, statement, roles)
    operand = _awaited_operand(block, expression, roles)
    call = expression if operand is None else operand
    return call.type in roles.call_nodes and _callee_leaf(block, call) in CLEANUP_CALLS


# [L3] The Last Name Segment Of A Call's Callee: `fs.promises.rm` gives `rm`. A Swift argument
# label such as `removeItem(at:)` is not part of the callee, so it gives `removeItem`.
def _callee_leaf(block: ParsedBlock, call: TreeSitterNode) -> str:
    callees = code_children(block, call)
    if not callees:
        return ""
    return text_of(block, callees[0]).replace("::", ".").rsplit(".", 1)[-1].strip()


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
    guarded = _guarded_body(block, catch_node)
    if guarded is None:
        return False
    roles, owner, body = guarded
    kinds = {_statement_kind(block, statement, roles) for statement in code_children(block, body)}
    if "sleep" not in kinds or not kinds <= {"sleep", "control"}:
        return False
    return not roles.cancel_clauses or _names_cancellation(block, owner, roles.cancel_clauses)


# [L0] Whether A Handler Guards A Try/Do Body That Is An Expected-Throw Guard: it calls an explicit
# test failure (assert.fail, ...), or it ends in a throw (`throw`/`raise`) of its own
def in_test_fail_guard(block: ParsedBlock, catch_node: TreeSitterNode) -> bool:
    guarded = _guarded_body(block, catch_node)
    if guarded is None:
        return False
    roles, _owner, body = guarded
    if _ends_in_throw(block, roles, body):
        return True
    return any(
        _callee_matches(block, node, TEST_FAIL_CALLS)
        for node in iter_nodes(body)
        if node.type in roles.call_nodes
    )


# [L1] Whether A Body's Last Statement Is A Throw, Looking Through Trailing Loop Bodies (the throw
# that ends a for-await or while loop is the statement that ends the try)
def _ends_in_throw(block: ParsedBlock, roles: SleepGuardRoles, body: TreeSitterNode) -> bool:
    statement = _last_statement(block, roles, body)
    return statement is not None and _is_throw(block, statement, roles)


# [L2] The Last Statement Of A Body, Descending Into Trailing Loop Bodies; None When Empty
def _last_statement(
    block: ParsedBlock, roles: SleepGuardRoles, body: TreeSitterNode
) -> TreeSitterNode | None:
    statements = code_children(block, body)
    while statements:
        last = statements[-1]
        if last.type not in roles.loop_nodes:
            return last
        loop_body = next(
            (kid for kid in code_children(block, last) if kid.type in roles.body_nodes), None
        )
        if loop_body is None:
            return last
        statements = code_children(block, loop_body)
    return None


# [L2] Whether A Statement Is A Throw: a throw statement node whose first word is the throw keyword
def _is_throw(block: ParsedBlock, statement: TreeSitterNode, roles: SleepGuardRoles) -> bool:
    if statement.type not in roles.throw_nodes:
        return False
    words = text_of(block, statement).split()
    return bool(words) and words[0] in roles.throw_words


# [L0] Whether An Expression Statement Wrapper (Swift `try`) Holds A SLEEP_CALL, Awaited Or Not
def wraps_sleep_call(block: ParsedBlock, wrapper: TreeSitterNode) -> bool:
    roles = SLEEP_GUARDS.get(block.spec.name)
    if roles is None:
        return False
    expression = _unwrap_statement(block, wrapper, roles)
    awaited = _awaited_operand(block, expression, roles)
    call = expression if awaited is None else awaited
    return call.type in roles.call_nodes and _is_sleep_call(block, call, roles)


# [L2] The Try/Do Owner And Body A Handler Guards, With The Language's Guard Roles, Or None
def _guarded_body(
    block: ParsedBlock, catch_node: TreeSitterNode
) -> tuple[SleepGuardRoles, TreeSitterNode, TreeSitterNode] | None:
    roles = SLEEP_GUARDS.get(block.spec.name)
    owner = catch_node.parent
    if roles is None or owner is None:
        return None
    body = next((kid for kid in owner.named_children if kid.type in roles.body_nodes), None)
    return None if body is None else (roles, owner, body)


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
    return _callee_matches(block, call, roles.sleep_calls)


# [L3] Whether A Call's Callee Text Is One Of `names`, Matched On A Dotted Segment Boundary
def _callee_matches(block: ParsedBlock, call: TreeSitterNode, names: frozenset[str]) -> bool:
    callees = code_children(block, call)
    if not callees:
        return False
    name = text_of(block, callees[0]).replace("::", ".")
    return any(name == target or name.endswith("." + target) for target in names)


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


# [L1] Python Broad Handler Whose Body Is Quiet (`pass`, an empty return, or a typed default)
def _silent_python_kind(block: ParsedBlock, clause: TreeSitterNode) -> str | None:
    kids = code_children(block, clause)
    if not kids or kids[-1].type != "block":
        return None
    caught = kids[:-1]
    if caught and not _is_broad_python(block, caught[0]):
        return None
    return _silent_body_kind(block, kids[-1])


# [L2] Kind Of A Body That Quietly Gives Up: "empty" for no statement, `pass`, a bare return or an
# empty-literal return; "sentinel" for one lone return of a typed default; None otherwise. The
# caller has already ruled out an intent comment anywhere in the handler.
def _silent_body_kind(block: ParsedBlock, body: TreeSitterNode | None) -> str | None:
    if body is None:
        return None
    statements = code_children(block, body)
    if not statements:
        return "empty"
    if len(statements) != 1:
        return None
    if statements[0].type == "pass_statement":
        return "empty"
    value = _returned_text(block, statements[0])
    if value is None:
        return None
    if value in SENTINEL_RETURNS:
        return "sentinel"
    return "empty" if value in EMPTY_RETURN_VALUES else None


# [L2] Whether A Comment Directly Before A Handler's Keyword States Intent (R10b): the nearest
# comment ends before the keyword, and only whitespace or closing braces lie between them
def _has_intent_comment_before(block: ParsedBlock, handler: TreeSitterNode) -> bool:
    owner = handler.parent
    if owner is None:
        return False
    comment = _nearest_comment_before(block, owner, handler.start_byte)
    if comment is None or not _states_intent(text_of(block, comment)):
        return False
    gap = block.source_bytes[comment.end_byte : handler.start_byte].decode("utf-8", "replace")
    return CLOSING_GAP.fullmatch(gap) is not None


# [L3] The Comment Under `owner` That Ends Latest At Or Before `offset`; None When There Is None
def _nearest_comment_before(
    block: ParsedBlock, owner: TreeSitterNode, offset: int
) -> TreeSitterNode | None:
    earlier = [
        kid
        for kid in iter_nodes(owner)
        if kid.type in block.spec.comment_nodes and kid.end_byte <= offset
    ]
    return max(earlier, key=lambda kid: kid.end_byte, default=None)


# [L2] Whether A Swift `catch` Names A Specific Error Type (`catch is X`, `catch let e as X`). A
# catch with no pattern, or a binding with no type, catches every error, and so does `Error`.
def _is_specific_swift_catch(block: ParsedBlock, handler: TreeSitterNode) -> bool:
    if handler.type != "catch_block":
        return False
    pattern = next((kid for kid in handler.named_children if kid.type == "pattern"), None)
    if pattern is None:
        return False
    return any(
        kid.type == "user_type" and text_of(block, kid) not in SWIFT_CATCH_ALL_TYPES
        for kid in iter_nodes(pattern)
    )


# [L3] The Text After `return` In A Return Statement (empty for a bare return), or None for others
def _returned_text(block: ParsedBlock, statement: TreeSitterNode) -> str | None:
    if statement.type not in {"return_statement", "control_transfer_statement"}:
        return None
    text = text_of(block, statement).strip().rstrip(";").strip()
    if not text.startswith("return"):
        return None
    return text.removeprefix("return").strip()


# [L2] Whether A Handler Holds A Comment That States Intent Anywhere In It. Trailing comments
# (`return None  # reason`) and comments on other lines both count.
def _has_intent_comment(block: ParsedBlock, handler: TreeSitterNode) -> bool:
    return any(
        _states_intent(text_of(block, kid))
        for kid in iter_nodes(handler)
        if kid.type in block.spec.comment_nodes
    )


# [L3] Whether A Comment States Intent (R10b): at least MIN_INTENT_WORDS words, and not all of them
# INTENT_STOPLIST tokens. A bare `# ignore` or `// noop` stays silent, while the vscode-style
# `// Do nothing if the file does not exist` is intent.
def _states_intent(comment: str) -> bool:
    words = WORD_PATTERN.findall(comment.lower())
    return len(words) >= MIN_INTENT_WORDS and not set(words) <= INTENT_STOPLIST


# [L3] Bare, Exception, Or BaseException Handler Type (with optional `as` alias)
def _is_broad_python(block: ParsedBlock, caught: TreeSitterNode) -> bool:
    target = caught.named_children[0] if caught.type == "as_pattern" else caught
    return target.type == "identifier" and text_of(block, target) in BROAD_PY_TYPES
