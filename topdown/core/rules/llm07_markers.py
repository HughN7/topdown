"""Test-runner marker detection per language for LLM-07 (Python, TS/JS, Rust)."""

from __future__ import annotations

import re

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

ENV_MARKERS = frozenset({"PYTEST_CURRENT_TEST", "UNITTEST_RUNNING"})
MODULE_MARKERS = frozenset({"pytest", "unittest"})
JS_ENV_FLAGS = frozenset(
    {
        "process.env.TEST",
        "process.env.VITEST",
        "process.env.JEST_WORKER_ID",
        "import.meta.vitest",
    }
)
ASSIGNMENT_TYPES = frozenset(
    {
        "assignment",
        "augmented_assignment",
        "assignment_expression",
        "augmented_assignment_expression",
    }
)
JS_GLOBALS = frozenset({"jest", "vitest", "vi"})
JS_EQUALITY = frozenset({"===", "==", "!==", "!="})
CFG_TEST = re.compile(r"#\s*\[\s*cfg\s*\(\s*test\s*\)\s*\]")
IN_OPERATOR = re.compile(r"\b(?:not\s+)?in\b")
ADVICE = "in production code -> inject test behavior via explicit L0 parameters."


# [L0] Message For A Test-Runner Branching Node In The Block's Language, Or None
def branching_message(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    name = block.spec.name
    if name == "python":
        return _python_message(block, node)
    if name in {"typescript", "tsx", "javascript"}:
        return _js_message(block, node)
    if name == "rust":
        return _rust_message(block, node)
    return None


# [L1] Python Env-Marker Strings And `"unittest" in sys.modules` Checks
def _python_message(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    if node.type == "string":
        value = _string_value(block, node)
        flagged = value in ENV_MARKERS and not _is_assignment_target(node)
        return f"Test-runner env check '{value}' {ADVICE}" if flagged else None
    if node.type != "comparison_operator":
        return None
    kids = node.named_children
    left = _string_value(block, kids[0]) if kids and kids[0].type == "string" else ""
    has_in = IN_OPERATOR.search(text_of(block, node)) is not None
    reads_modules = any(_is_modules_attr(block, kid) for kid in kids[1:])
    if left in MODULE_MARKERS and has_in and reads_modules:
        return f"Test-runner module check '{left}' {ADVICE}"
    return None


# [L1] TS/JS NODE_ENV comparisons, VITEST/JEST env flags, and jest/vitest globals
def _js_message(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    flagged = f"Test-runner env branching {ADVICE}"
    is_flag_read = text_of(block, node) in JS_ENV_FLAGS and not _is_assignment_target(node)
    if node.type == "member_expression" and is_flag_read:
        return flagged
    if node.type == "binary_expression" and _is_node_env_test(block, node):
        return flagged
    if node.type == "unary_expression" and _is_typeof_test_global(block, node):
        return f"Test-runner global check {ADVICE}"
    return None


# [L1] Rust `cfg!(test)` macro calls and inline `#[cfg(test)]` attributes in fn bodies
def _rust_message(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    if node.type == "macro_invocation":
        macro = node.child_by_field_name("macro")
        is_cfg = macro is not None and text_of(block, macro) == "cfg"
        body = "".join(text_of(block, node).split())
        return f"Test-runner cfg!(test) check {ADVICE}" if is_cfg and "(test)" in body else None
    if node.type == "attribute_item" and CFG_TEST.search(text_of(block, node)):
        return f"Inline #[cfg(test)] {ADVICE}"
    return None


# [L3] Whether A Node Is Written To (`process.env.X = v`, `os.environ["X"] = v`), Not Read
def _is_assignment_target(node: TreeSitterNode) -> bool:
    target = node.parent if node.parent is not None and node.parent.type == "subscript" else node
    holder = target.parent
    if holder is None or holder.type not in ASSIGNMENT_TYPES:
        return False
    left = holder.child_by_field_name("left")
    return left is not None and (left.start_byte, left.end_byte) == (
        target.start_byte,
        target.end_byte,
    )


# [L3] Whether A Node Is `<something>.modules`
def _is_modules_attr(block: ParsedBlock, node: TreeSitterNode) -> bool:
    attr = node.child_by_field_name("attribute") if node.type == "attribute" else None
    return attr is not None and text_of(block, attr) == "modules"


# [L3] Unquoted Content Of A Simple String Node
def _string_value(block: ParsedBlock, node: TreeSitterNode) -> str:
    return text_of(block, node).strip("\"'")


# [L3] `process.env.NODE_ENV === "test"` in either operand order
def _is_node_env_test(block: ParsedBlock, node: TreeSitterNode) -> bool:
    op_node = node.child_by_field_name("operator")
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if op_node is None or left is None or right is None:
        return False
    if text_of(block, op_node) not in JS_EQUALITY:
        return False
    sides = {text_of(block, left), text_of(block, right)}
    return "process.env.NODE_ENV" in sides and bool(sides & {'"test"', "'test'", "`test`"})


# [L3] `typeof jest` / `typeof vitest` / `typeof vi`
def _is_typeof_test_global(block: ParsedBlock, node: TreeSitterNode) -> bool:
    op_node = node.child_by_field_name("operator")
    arg = node.child_by_field_name("argument")
    if op_node is None or arg is None or text_of(block, op_node) != "typeof":
        return False
    return arg.type == "identifier" and text_of(block, arg) in JS_GLOBALS
