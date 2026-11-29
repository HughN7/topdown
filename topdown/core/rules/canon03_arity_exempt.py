"""CANON-03/arity exemptions: imposed signatures, Swift stored-field inits, Zig extern, decorators.

C prototypes and Rust items inside `extern` blocks are not function units (`specs.py`
`function_nodes`), so they never reach this module; the arity unit tests pin that behaviour.
"""

from __future__ import annotations

import re
from typing import Protocol, cast

from topdown.core.lang_adapters import LanguageAdapter
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.rules.canon03_arity_init import is_stored_field_init
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

RUST_SKIPPED_SIBLINGS = frozenset({"line_comment", "block_comment"})
ATTR_PATH_PATTERN = re.compile(r"#\[\s*([\w:]+)")


# [L2] Node Protocol Extension Exposing The Previous Named Sibling (Attribute Walks)
class _SiblingNode(TreeSitterNode, Protocol):
    @property
    def prev_named_sibling(self) -> _SiblingNode | None: ...


# [L0] Exempt Functions: Imposed Signatures, Stored-Field Inits, Zig Extern, Listed Decorators
def is_exempt(block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter) -> bool:
    if imposition_of(block, entry.node) is Imposition.IMPOSED:
        return True
    if is_stored_field_init(block, entry.node):
        return True
    if _is_foreign_declaration(block, entry.node):
        return True
    entries = tuple(_dotted(name) for name in adapter.arity_exempt_decorators)
    return _matches_any(_decorator_paths(block, entry.node), entries)


# [L1] Whether Any Decorator Path Ends With Any Listed Entry On Whole Dot Segments
def _matches_any(paths: list[str], entries: tuple[str, ...]) -> bool:
    return any(_segment_suffix(path, entry) for path in paths for entry in entries)


# [L3] Whether A Dotted Path Ends With The Entry's Segments (`x.app.command` ends with `command`)
def _segment_suffix(path: str, entry: str) -> bool:
    parts = path.split(".")
    tail = entry.split(".")
    return len(tail) <= len(parts) and parts[len(parts) - len(tail) :] == tail


# [L1] Dotted Paths Of The Decorators (Python) Or Attributes (Rust) Written Above A Function
def _decorator_paths(block: ParsedBlock, fn_node: TreeSitterNode) -> list[str]:
    if block.spec.name == "python":
        return _python_decorator_paths(block, fn_node)
    if block.spec.name == "rust":
        return [_attribute_path(block, node) for node in _rust_attr_nodes(fn_node)]
    return []


# [L2] Python Decorator Callee Paths (`@COMMANDS.command(...)` gives COMMANDS.command)
def _python_decorator_paths(block: ParsedBlock, fn_node: TreeSitterNode) -> list[str]:
    wrapper = fn_node.parent
    if wrapper is None or wrapper.type != "decorated_definition":
        return []
    return [
        _dotted(text_of(block, deco.named_children[0]).split("(", 1)[0])
        for deco in wrapper.named_children
        if deco.type == "decorator" and deco.named_children
    ]


# [L2] Rust Attribute Path (`#[tauri::command(...)]` gives tauri.command)
def _attribute_path(block: ParsedBlock, node: TreeSitterNode) -> str:
    match = ATTR_PATH_PATTERN.match(text_of(block, node))
    return _dotted(match.group(1)) if match else ""


# [L2] Rust attribute_item Siblings Directly Above A Function (Comments Skipped)
def _rust_attr_nodes(node: TreeSitterNode) -> list[TreeSitterNode]:
    attrs: list[TreeSitterNode] = []
    sibling = cast(_SiblingNode, node).prev_named_sibling
    while sibling is not None:
        if sibling.type == "attribute_item":
            attrs.append(sibling)
        elif sibling.type not in RUST_SKIPPED_SIBLINGS:
            break
        sibling = sibling.prev_named_sibling
    return attrs


# [L3] Path Spelled With Dots: `::` Becomes `.` And Spaces Go
def _dotted(text: str) -> str:
    return text.strip().replace("::", ".").replace(" ", "")


# [L1] Zig `extern fn` Declaration: The `extern` Keyword And No Body Block (Defined Elsewhere)
def _is_foreign_declaration(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return (
        block.spec.name == "zig"
        and fn_node.type == "function_declaration"
        and any(kid.type == "extern" for kid in fn_node.children)
        and not any(kid.type == "block" for kid in fn_node.children)
    )
