"""LLM-06 helpers: per-language private-function eligibility and declaration-span bookkeeping."""

from __future__ import annotations

import ast
import functools
from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

JS_FAMILY = frozenset({"typescript", "tsx", "javascript"})
ASSIGNMENT_NODES = frozenset({"assignment", "augmented_assignment"})
SWIFT_PRIVATE_MODIFIERS = frozenset({b"private", b"fileprivate"})


class SpanRange(NamedTuple):
    """Inclusive start/end byte or line span."""

    start: int
    end: int


class DeclSpans(NamedTuple):
    """Declaration byte spans and absorbed-overload line spans grouped by function name."""

    byte_spans: dict[str, list[SpanRange]]
    overload_spans: dict[str, list[SpanRange]]


# [L0] Whether A Top-Level Function Is Private By The Language's Own Convention
def is_private_function(
    entry: FunctionEntry, *, spec: LanguageSpec, exported_all: frozenset[str]
) -> bool:
    if spec.name == "python":
        return _is_private_python(entry, exported_all)
    if spec.name in JS_FAMILY:
        return _is_private_js(entry)
    if spec.name == "rust":
        return _is_private_rust(entry, spec)
    if spec.name == "swift":
        return _is_private_swift(entry)
    return False


# [L0] Rust: Whether The File Declares Body-Less `mod x;` Children Whose Items Live Elsewhere
def declares_child_module_files(block: ParsedBlock) -> bool:
    return block.spec.name == "rust" and bool(block.inline_mods)


# Every rule asks per function; one file's answer is built once. Holding the last two root nodes
# keeps only the current file's tree alive.
@functools.lru_cache(maxsize=2)
# [L0] String Entries Of A Module-Level `__all__ = [...]` (Python)
def extract_python_all_exports(root: TreeSitterNode, source_bytes: bytes) -> frozenset[str]:
    stack: list[TreeSitterNode] = [
        value for stmt in _statements(root) if (value := _all_value(stmt, source_bytes)) is not None
    ]
    exports: set[str] = set()
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.named_children))
        if node.type == "string" and (literal := _string_literal(node, source_bytes)) is not None:
            exports.add(literal)
    return frozenset(exports)


# [L1] Byte And Overload-Line Spans Of Each Candidate's Own Declaration
def build_decl_spans(top_functions: Sequence[FunctionEntry], names: set[str]) -> DeclSpans:
    byte_spans: dict[str, list[SpanRange]] = {}
    overload_spans: dict[str, list[SpanRange]] = {}
    for entry in top_functions:
        if entry.name not in names:
            continue
        node = _declaration_node(entry.node)
        byte_spans.setdefault(entry.name, []).append(SpanRange(node.start_byte, node.end_byte))
        anchors = [
            SpanRange(anchor.outer_start_line, anchor.end_line) for anchor in entry.overload_anchors
        ]
        overload_spans.setdefault(entry.name, []).extend(anchors)
    return DeclSpans(byte_spans, {name: spans for name, spans in overload_spans.items() if spans})


# [L1] True When An Identifier Sits Inside The Function's Own Declaration
def is_in_decl_spans(
    ident: TreeSitterNode, byte_spans: Sequence[SpanRange], overload_spans: Sequence[SpanRange]
) -> bool:
    if any(span.start <= ident.start_byte and ident.end_byte <= span.end for span in byte_spans):
        return True
    line = ident.start_point[0] + 1
    return any(span.start <= line <= span.end for span in overload_spans)


# [L2] Python: Underscore-Named, Undecorated, Non-Dunder, Not In __all__
def _is_private_python(entry: FunctionEntry, exported_all: frozenset[str]) -> bool:
    name = entry.name
    is_dunder = name.startswith("__") and name.endswith("__")
    parent = entry.node.parent
    is_decorated = entry.outer_start_line != entry.start_line or (
        parent is not None and parent.type == "decorated_definition"
    )
    return (
        name.startswith("_")
        and not is_dunder
        and not is_decorated
        and not entry.overload_anchors
        and name not in exported_all
    )


# [L2] JS/TS: Not Wrapped In An export Statement
def _is_private_js(entry: FunctionEntry) -> bool:
    cur = entry.node.parent
    while cur is not None and cur.type != "program":
        if cur.type == "export_statement":
            return False
        cur = cur.parent
    return True


# [L2] Rust: No `pub`, Not `main`, No Attribute Such As #[test]
def _is_private_rust(entry: FunctionEntry, spec: LanguageSpec) -> bool:
    if entry.name == "main" or any(ch.type == "visibility_modifier" for ch in entry.node.children):
        return False
    return not _has_rust_attribute(entry.node, spec.comment_nodes)


# [L2] Swift: Explicit `private` / `fileprivate` Modifier Only
def _is_private_swift(entry: FunctionEntry) -> bool:
    modifiers = next((ch for ch in entry.node.named_children if ch.type == "modifiers"), None)
    return modifiers is not None and any(
        mod.type == "visibility_modifier" and mod.text in SWIFT_PRIVATE_MODIFIERS
        for mod in modifiers.named_children
    )


# [L3] Top-Level Statements With Expression Wrappers Removed
def _statements(root: TreeSitterNode) -> list[TreeSitterNode]:
    return [
        child.named_children[0]
        if child.type == "expression_statement" and child.named_children
        else child
        for child in root.named_children
    ]


# [L3] Right-Hand Side Of `__all__ = ...` / `__all__ += ...`
def _all_value(stmt: TreeSitterNode, source_bytes: bytes) -> TreeSitterNode | None:
    if stmt.type not in ASSIGNMENT_NODES:
        return None
    left = stmt.child_by_field_name("left")
    if left is None or source_bytes[left.start_byte : left.end_byte] != b"__all__":
        return None
    return stmt.child_by_field_name("right")


# [L3] Evaluated Value Of A Python String Literal Node, If It Is Plain
def _string_literal(node: TreeSitterNode, source_bytes: bytes) -> str | None:
    raw = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
    try:
        value = ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        return None
    return value if isinstance(value, str) else None


# [L3] Node Whose Span Counts As The Declaration (Arrow Functions Use Their Declarator)
def _declaration_node(node: TreeSitterNode) -> TreeSitterNode:
    parent = node.parent
    if (
        node.type == "arrow_function"
        and parent is not None
        and parent.type == "variable_declarator"
    ):
        return parent
    return node


# [L3] Whether The Closest Preceding Non-Comment Sibling Is An Attribute Item
def _has_rust_attribute(fn_node: TreeSitterNode, comment_nodes: frozenset[str]) -> bool:
    parent = fn_node.parent
    if parent is None:
        return False
    siblings = [ch for ch in parent.named_children if ch.start_byte < fn_node.start_byte]
    previous = [ch for ch in siblings if ch.type not in comment_nodes]
    return bool(previous) and previous[-1].type == "attribute_item"
