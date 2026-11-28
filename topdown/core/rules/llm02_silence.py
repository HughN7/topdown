"""Silent-handler predicates for LLM-02 (Python except, TS/JS catch, Swift catch blocks)."""

from __future__ import annotations

import re

from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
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
