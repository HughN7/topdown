"""Svelte single-file-component script and markup extraction over one outer tree-sitter parse."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from topdown.core.ir.nodes import decode_text, first_child, node_text
from topdown.core.ir.parser_loader import GrammarFacts, facts_for, get_language_parser
from topdown.core.ts_node import TreeSitterNode

ScriptKind = Literal["instance", "module"]
ScriptLang = Literal["javascript", "typescript"]
LANG_ALIASES: dict[str, ScriptLang] = {
    "js": "javascript",
    "javascript": "javascript",
    "ts": "typescript",
    "typescript": "typescript",
}
NON_SCRIPT_SKIPPED = frozenset({"script_element", "style_element", "comment"})


class SvelteParseError(Exception):
    """Raised when a Svelte component or one of its script blocks cannot be analyzed."""


@dataclass(frozen=True)
class SvelteScriptBlock:
    """One <script> block padded so its line and column offsets match the original file."""

    kind: ScriptKind
    lang: ScriptLang
    padded_source: str
    start_line: int
    start_col: int


@dataclass(frozen=True)
class SvelteComponent:
    """Script blocks plus the template markup text found outside script/style/comments."""

    blocks: tuple[SvelteScriptBlock, ...]
    markup_text: str


# [L0] Parse A Svelte Component Once
def parse_svelte_component(
    source: str, file_path: str, facts: Mapping[str, GrammarFacts] | None = None
) -> SvelteComponent:
    parser, err = get_language_parser("svelte", facts_for(facts, "svelte"))
    if parser is None:
        raise SvelteParseError(f"{file_path}: {err}")
    source_bytes = source.encode("utf-8")
    root = parser.parse(source_bytes).root_node
    if root.has_error:
        line = find_first_error_line(root)
        raise SvelteParseError(f"{file_path}:{line}: Malformed Svelte syntax.")
    blocks: list[SvelteScriptBlock] = []
    for node in root.children:
        if node.type == "script_element":
            blocks.append(_build_script_block(node, file_path))
    _reject_duplicate_kinds(blocks, file_path)
    markup_nodes = [node for node in root.children if node.type not in NON_SCRIPT_SKIPPED]
    markup = "\n".join(node_text(source_bytes, node) for node in markup_nodes)
    return SvelteComponent(tuple(blocks), markup if blocks else "")


# [L1] Build A Coordinate-Padded Script Block
def _build_script_block(script_node: TreeSitterNode, file_path: str) -> SvelteScriptBlock:
    start_tag = first_child(script_node, "start_tag")
    if start_tag is None:
        line = script_node.start_point[0] + 1
        raise SvelteParseError(f"{file_path}:{line}: Malformed <script> start tag.")
    kind, lang = _script_kind_and_lang(start_tag, file_path)
    raw_node = first_child(script_node, "raw_text")
    point = raw_node.start_point if raw_node is not None else start_tag.end_point
    raw_text = decode_text(raw_node.text) if raw_node is not None else ""
    start_line, start_col = point[0] + 1, point[1]
    padded = ("\n" * (start_line - 1)) + (" " * start_col) + raw_text
    return SvelteScriptBlock(kind, lang, padded, start_line, start_col)


# [L2] Resolve Script Kind And Language From The Start Tag
def _script_kind_and_lang(
    start_tag: TreeSitterNode, file_path: str
) -> tuple[ScriptKind, ScriptLang]:
    attrs = [pair for node in start_tag.children if (pair := _attribute_pair(node)) is not None]
    is_module = any(
        name == "module" or (name == "context" and val == "module") for name, val in attrs
    )
    kind: ScriptKind = "module" if is_module else "instance"
    lang_values = [val for name, val in attrs if name == "lang"]
    if not lang_values:
        return kind, "javascript"
    tag_line = start_tag.start_point[0] + 1
    raw_lang = lang_values[-1]
    if raw_lang is None:
        raise SvelteParseError(f"{file_path}:{tag_line}: Unsupported valueless <script lang>.")
    resolved = LANG_ALIASES.get(raw_lang.strip().lower())
    if resolved is None:
        raise SvelteParseError(f'{file_path}:{tag_line}: Unsupported <script lang="{raw_lang}">.')
    return kind, resolved


# [L3] Read One Attribute As (lowercased name, optional value)
def _attribute_pair(node: TreeSitterNode) -> tuple[str, str | None] | None:
    if node.type != "attribute":
        return None
    name_node = first_child(node, "attribute_name")
    if name_node is None:
        return None
    name = decode_text(name_node.text).lower()
    quoted = first_child(node, "quoted_attribute_value")
    value_node = first_child(quoted if quoted is not None else node, "attribute_value")
    if value_node is not None:
        return name, decode_text(value_node.text)
    return name, ("" if quoted is not None else None)


# [L3] Raise When The Component Declares Two Scripts Of The Same Kind
def _reject_duplicate_kinds(blocks: list[SvelteScriptBlock], file_path: str) -> None:
    seen: set[str] = set()
    for block in blocks:
        if block.kind in seen:
            raise SvelteParseError(
                f"{file_path}:{block.start_line}: Duplicate {block.kind} <script> block."
            )
        seen.add(block.kind)


# [L2] 1-Based Line Of The First Syntax Error (First ERROR Or MISSING Node In Pre-Order)
def find_first_error_line(root_node: TreeSitterNode) -> int:
    stack: list[TreeSitterNode] = [root_node]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            return _error_line(node, root_node)
        stack.extend(reversed(node.children))
    return root_node.start_point[0] + 1


# [L3] MISSING At EOF: The Unclosed Parent; Root ERROR: Its First Broken Child; Else The Node
def _error_line(node: TreeSitterNode, root_node: TreeSitterNode) -> int:
    parent = node.parent
    if node.is_missing and parent is not None and node.start_byte >= root_node.end_byte:
        return parent.start_point[0] + 1
    if node.is_error and parent is None:
        broken = next((kid for kid in node.children if kid.has_error or not kid.is_named), node)
        return broken.start_point[0] + 1
    return node.start_point[0] + 1
