"""Test classification: `[paths]` globs per file and attribute rules per item (pure; no I/O)."""

from __future__ import annotations

import re

from topdown.core.config import TopdownConfig
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import TEST_PATH_PATTERN, FunctionEntry, ParsedBlock
from topdown.core.specs import spec_for_path
from topdown.core.ts_node import TreeSitterNode

_GLOB_TOKEN = re.compile(r"\*\*/|/\*\*$|\*\*|\*|\?|.")
_GLOB_REGEX = {"**/": "(?:.*/)?", "/**": "/.*", "**": ".*", "*": "[^/]*", "?": "[^/]"}
_ATTR_NAME = re.compile(r"(?:#\[|@)\s*(?:\w+\s*::\s*)*(\w+)")
_ATTR_LEADS = ("#[", "@")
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
    return False


# [L1] Built-In Path Rules: TEST_PATH_PATTERN, Then The Path's Language Adapter Globs
def _built_in_test_path(rel_posix: str) -> bool:
    if TEST_PATH_PATTERN.search(rel_posix) is not None:
        return True
    spec = spec_for_path(rel_posix)
    return spec is not None and _matches_any(adapter_for(spec.name).test_path_globs, rel_posix)


# [L1] Rust Test Item: Inside A cfg(test) Span, Or Preceded By A test/bench Attribute
def _rust_test_item(block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter) -> bool:
    if entry.start_line in block.cfg_test_lines:
        return True
    return _has_test_attr(block.raw_lines, entry.start_line, adapter.test_item_attrs)


# [L1] Swift Test Item: Preceded By @Test/@Suite, Or Enclosing Type Inherits XCTestCase/@Suite
def _swift_test_item(block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter) -> bool:
    if _has_test_attr(block.raw_lines, entry.start_line, adapter.test_item_attrs):
        return True
    container = _enclosing_type(entry.node)
    if container is None:
        return False
    if _type_header_words(block.source_bytes, container) & set(adapter.test_container_bases):
        return True
    return _has_test_attr(block.raw_lines, container.start_point[0] + 1, adapter.test_item_attrs)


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


# [L2] Does An Item Carry One Of The Named Attributes (Its Own Line Or Attribute Lines Above)
def _has_test_attr(raw_lines: tuple[str, ...], line: int, attrs: tuple[str, ...]) -> bool:
    return any(name in attrs for name in _attr_names_at(raw_lines, line))


# [L2] Match A Repo-Relative Path Against Any Glob In The Sequence
def _matches_any(patterns: tuple[str, ...], rel_posix: str) -> bool:
    return any(glob_match(pattern, rel_posix) for pattern in patterns)


# [L3] Attribute Names On An Item's Own Line And On The Attribute Lines Directly Above It
def _attr_names_at(raw_lines: tuple[str, ...], line: int) -> list[str]:
    names = _ATTR_NAME.findall(raw_lines[line - 1])
    idx = line - 2
    while idx >= 0:
        text = raw_lines[idx].lstrip()
        if text.startswith(_ATTR_LEADS):
            names.extend(_ATTR_NAME.findall(text))
        elif not text.startswith("//"):
            break
        idx -= 1
    return names


# [L3] Match A Path Against A Glob (`**/` Spans Zero Or More Directories; `*` Stays In One)
def glob_match(pattern: str, path: str) -> bool:
    tokens = _GLOB_TOKEN.findall(pattern)
    regex = "".join(_GLOB_REGEX.get(token, re.escape(token)) for token in tokens)
    return re.fullmatch(regex, path) is not None
