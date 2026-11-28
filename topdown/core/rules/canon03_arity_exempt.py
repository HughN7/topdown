"""CANON-03/arity exemptions: trait impls, Swift overrides, conformances, listed decorators."""

from __future__ import annotations

import re
from typing import Protocol, cast

from topdown.core.lang_adapters import LanguageAdapter
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

RUST_SKIPPED_SIBLINGS = frozenset({"line_comment", "block_comment"})
ATTR_PATH_PATTERN = re.compile(r"#\[\s*([\w:]+)")


# [L2] Node Protocol Extension Exposing The Previous Named Sibling (Attribute Walks)
class _SiblingNode(TreeSitterNode, Protocol):
    @property
    def prev_named_sibling(self) -> _SiblingNode | None: ...


# [L0] Exempt Functions: Trait Impls, Swift Overrides, Conformance Extensions, Listed Decorators
def is_exempt(block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter) -> bool:
    if block.spec.name == "rust" and _in_trait_impl(entry.node):
        return True
    if block.spec.name == "swift" and (
        _is_override(block, entry.node) or _in_conformance_extension(entry.node)
    ):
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


# [L1] Whether The Function Is A Rust Method Inside `impl Trait for T`
def _in_trait_impl(node: TreeSitterNode) -> bool:
    current = node.parent
    while current is not None and current.type != "impl_item":
        current = current.parent
    return current is not None and current.child_by_field_name("trait") is not None


# [L1] Swift `override` Member Modifier On A Function Declaration
def _is_override(block: ParsedBlock, node: TreeSitterNode) -> bool:
    return any(
        text_of(block, kid) == "override"
        for modifiers in node.named_children
        if modifiers.type == "modifiers"
        for kid in modifiers.named_children
        if kid.type == "member_modifier"
    )


# [L1] Whether The Enclosing Swift Type Is An `extension T: P` (A Declared Conformance)
def _in_conformance_extension(node: TreeSitterNode) -> bool:
    current = node.parent
    while current is not None and current.type != "class_declaration":
        current = current.parent
    if current is None:
        return False
    kind = current.child_by_field_name("declaration_kind")
    return (
        kind is not None
        and kind.type == "extension"
        and any(kid.type == "inheritance_specifier" for kid in current.named_children)
    )
