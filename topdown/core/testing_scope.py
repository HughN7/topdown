"""Test classification: `[paths]` globs per file and attribute rules per item (pure; no I/O)."""

from __future__ import annotations

import re
from typing import Protocol, cast

from topdown.core.config import TopdownConfig
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import TEST_PATH_PATTERN, FunctionEntry, ParsedBlock
from topdown.core.specs import spec_for_path
from topdown.core.ts_node import TreeSitterNode

_GLOB_TOKEN = re.compile(r"\*\*/|/\*\*$|\*\*|\*|\?|.")
_GLOB_REGEX = {"**/": "(?:.*/)?", "/**": "/.*", "**": ".*", "*": "[^/]*", "?": "[^/]"}
_ATTR_NAME = re.compile(r"[#\[@\s]*(?:\w+\s*::\s*)*(\w+)")
_RUST_SKIPPED_SIBLINGS = frozenset({"line_comment", "block_comment"})
_WORD = re.compile(r"\w+")


# [L0] Is This Repo-Relative Path Test Code (not_test_globs win; test_globs replace built-ins)
def is_test_path(rel_posix: str, config: TopdownConfig) -> bool:
    paths = config.paths
    if _matches_any(paths.not_test_globs, rel_posix):
        return False
    if paths.test_globs:
        return _matches_any(paths.test_globs, rel_posix)
    return _built_in_test_path(rel_posix)


# [L0] Is This Function Entry A Test Item (Rust cfg(test)/attribute, Swift XCTest/@Test/@Suite)
def is_test_item(block: ParsedBlock, entry: FunctionEntry) -> bool:
    adapter = adapter_for(block.spec.name)
    if block.spec.name == "rust":
        return _rust_test_item(block, entry, adapter)
    if block.spec.name == "swift":
        return _swift_test_item(block, entry, adapter)
    if block.spec.name == "zig":
        return _inside_zig_test(entry.node)
    return False


# [L1] Built-In Path Rules: TEST_PATH_PATTERN, Then The Path's Language Adapter Globs
def _built_in_test_path(rel_posix: str) -> bool:
    if TEST_PATH_PATTERN.search(rel_posix) is not None:
        return True
    spec = spec_for_path(rel_posix)
    return spec is not None and _matches_any(adapter_for(spec.name).test_path_globs, rel_posix)


# [L1] Rust Test Item: Inside A cfg(test) Span, Or Preceded By A test-like Or bench Attribute
def _rust_test_item(block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter) -> bool:
    if entry.start_line in block.cfg_test_lines:
        return True
    names = (_attr_name(node) for node in _rust_attr_nodes(entry.node))
    return any(_is_rust_test_name(name, adapter.test_item_attrs) for name in names)


# [L2] Rust Test Attribute Name: Last Path Segment Ends With "test", Or Is A Named Attribute
def _is_rust_test_name(name: str | None, attrs: tuple[str, ...]) -> bool:
    return name is not None and (name.endswith("test") or name in attrs)


# [L1] Swift Test Item: Preceded By @Test/@Suite, Or Enclosing Type Inherits XCTestCase/@Suite
def _swift_test_item(block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter) -> bool:
    if _has_test_attr(_swift_attr_nodes(entry.node), adapter.test_item_attrs):
        return True
    container = _enclosing_type(entry.node)
    if container is None:
        return False
    if _type_header_words(block.source_bytes, container) & set(adapter.test_container_bases):
        return True
    return _has_test_attr(_swift_attr_nodes(container), adapter.test_item_attrs)


# [L2] Zig Test Item: A Function Declared Inside A `test "..." { }` Block
def _inside_zig_test(node: TreeSitterNode) -> bool:
    current = node.parent
    while current is not None and current.type != "test_declaration":
        current = current.parent
    return current is not None


# [L2] Nearest Enclosing Swift Type Declaration Node, If Any
def _enclosing_type(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type != "class_declaration":
        current = current.parent
    return current


# [L2] Identifier Words Of A Type Declaration's Header (Text Before Its Body Brace)
def _type_header_words(source_bytes: bytes, node: TreeSitterNode) -> set[str]:
    header = source_bytes[node.start_byte : node.end_byte].split(b"{", 1)[0]
    return set(_WORD.findall(header.decode("utf-8", errors="replace")))


# [L2] Does Any Attribute Node Carry One Of The Named Test Attributes
def _has_test_attr(attr_nodes: list[TreeSitterNode], attrs: tuple[str, ...]) -> bool:
    return any(_attr_name(node) in attrs for node in attr_nodes)


# [L2] Match A Repo-Relative Path Against Any Glob In The Sequence
def _matches_any(patterns: tuple[str, ...], rel_posix: str) -> bool:
    return any(glob_match(pattern, rel_posix) for pattern in patterns)


# [L2] Rust attribute_item Siblings Directly Above A Function (Comments Skipped)
def _rust_attr_nodes(node: TreeSitterNode) -> list[TreeSitterNode]:
    attrs: list[TreeSitterNode] = []
    sibling = cast(_SiblingNode, node).prev_named_sibling
    while sibling is not None:
        if sibling.type == "attribute_item":
            attrs.append(sibling)
        elif sibling.type not in _RUST_SKIPPED_SIBLINGS:
            break
        sibling = sibling.prev_named_sibling
    return attrs


# [L2] Node Protocol Extension Exposing The Previous Named Sibling (Walks Attributes In O(k))
class _SiblingNode(TreeSitterNode, Protocol):
    @property
    def prev_named_sibling(self) -> _SiblingNode | None: ...


# [L2] Swift Attribute Nodes In A Declaration's Modifiers (@Test, @Suite, @MainActor, ...)
def _swift_attr_nodes(node: TreeSitterNode) -> list[TreeSitterNode]:
    return [
        attr
        for modifiers in node.named_children
        if modifiers.type == "modifiers"
        for attr in modifiers.named_children
        if attr.type == "attribute"
    ]


# [L3] Attribute Name Of An attribute_item Or Swift attribute Node (`tokio::test(...)` Gives test)
def _attr_name(node: TreeSitterNode) -> str | None:
    match = _ATTR_NAME.match((node.text or b"").decode("utf-8", errors="replace"))
    return match.group(1) if match else None


# [L3] Match A Path Against A Glob (`**/` Spans Zero Or More Directories; `*` Stays In One)
def glob_match(pattern: str, path: str) -> bool:
    tokens = _GLOB_TOKEN.findall(pattern)
    regex = "".join(_GLOB_REGEX.get(token, re.escape(token)) for token in tokens)
    return re.fullmatch(regex, path) is not None
