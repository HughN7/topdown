"""Svelte single-file-component script and markup extraction over one outer tree-sitter parse."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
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
TAG_TYPES = frozenset({"start_tag", "end_tag"})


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
    """Script blocks, the template markup text, and the first markup-only syntax error line.

    `markup_error_line` is None when the markup parsed clean; a markup error keeps the script
    blocks and is reported by the caller as a partial-check diagnostic.
    """

    blocks: tuple[SvelteScriptBlock, ...]
    markup_text: str
    markup_error_line: int | None = None


# [L0] Parse A Svelte Component Once
def parse_svelte_component(
    source: str, file_path: str, facts: Mapping[str, GrammarFacts] | None = None
) -> SvelteComponent:
    parser, err = get_language_parser("svelte", facts_for(facts, "svelte"))
    if parser is None:
        raise SvelteParseError(f"{file_path}: {err}")
    source_bytes = source.encode("utf-8")
    root = parser.parse(source_bytes).root_node
    script_line, markup_line = _classify_error_lines(root)
    if script_line is not None:
        raise SvelteParseError(f"{file_path}:{script_line}: Malformed Svelte syntax.")
    blocks: list[SvelteScriptBlock] = []
    for node in root.children:
        if node.type == "script_element":
            blocks.append(_build_script_block(node, file_path))
    _reject_duplicate_kinds(blocks, file_path)
    markup_nodes = [node for node in root.children if node.type not in NON_SCRIPT_SKIPPED]
    markup = "\n".join(node_text(source_bytes, node) for node in markup_nodes)
    return SvelteComponent(tuple(blocks), markup if blocks else "", markup_line)


# [L1] First Error Line Of Each Kind: Script-Related (Must Raise) And Markup-Only (Partial)
def _classify_error_lines(root_node: TreeSitterNode) -> tuple[int | None, int | None]:
    if not root_node.has_error:
        return None, None
    script_starts = _script_tag_starts(root_node)
    script_lines: list[int] = []
    markup_line: int | None = None
    for node in _walk(root_node):
        if not (node.is_error or node.is_missing):
            continue
        line = _error_line(node, root_node)
        if _touches_script(node, script_starts):
            script_lines.append(line)
        elif markup_line is None:
            markup_line = line
    stray = _stray_script_line(root_node)
    if stray is not None:
        script_lines.append(stray)
    if markup_line is None:  # e.g. an unclosed element: has_error with no ERROR/MISSING node
        markup_line = find_first_error_line(root_node)
    return (min(script_lines) if script_lines else None), markup_line


# [L2] Line Of The First <script> Nested Under Markup (Not Top-Level, Not Inside <svelte:head>)
def _stray_script_line(root_node: TreeSitterNode) -> int | None:
    for node in _walk(root_node):
        if node.type != "script_element":
            continue
        ancestors = _ancestors(node)
        names = [_start_tag_name(anc) for anc in ancestors]
        if len(ancestors) > 1 and b"svelte:head" not in names:
            return node.start_point[0] + 1
    return None


# [L3] Lowercased Start-Tag Name Of An Element (Empty When It Has No Start Tag, Such As Root)
def _start_tag_name(node: TreeSitterNode) -> bytes:
    start_tag = first_child(node, "start_tag")
    if start_tag is None:
        return b""
    name = first_child(start_tag, "tag_name")
    return (name.text or b"").lower() if name is not None else b""


# [L2] Start Offsets Of Every <script> Element Or <script> Tag Name (Nested Ones Included)
def _script_tag_starts(root_node: TreeSitterNode) -> tuple[int, ...]:
    return tuple(
        node.start_byte
        for node in _walk(root_node)
        if node.type == "script_element"
        or (node.type == "tag_name" and (node.text or b"").lower() == b"script")
    )


# [L2] An Error Touches A Script When It Sits Inside A <script> Element, Its Own Span Names One,
# Or An Enclosing Start/End Tag Names One (A Broken Script Tag Swallowed By Markup Recovery)
def _touches_script(node: TreeSitterNode, script_starts: tuple[int, ...]) -> bool:
    ancestors = _ancestors(node)
    if any(item.type == "script_element" for item in ancestors):
        return True
    if _span_has_start(node, script_starts):
        return True
    tags = [item for item in ancestors if item.type in TAG_TYPES]
    return any(_span_has_start(tag, script_starts) for tag in tags)


# [L3] Every Ancestor Of A Node, Nearest First
def _ancestors(node: TreeSitterNode) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    parent = node.parent
    while parent is not None:
        found.append(parent)
        parent = parent.parent
    return found


# [L3] Whether Any Script Start Offset Falls Inside The Node's Byte Span
def _span_has_start(node: TreeSitterNode, script_starts: tuple[int, ...]) -> bool:
    return any(node.start_byte <= start < node.end_byte for start in script_starts)


# [L3] Pre-Order Walk Of Every Node Under A Root
def _walk(root_node: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack: list[TreeSitterNode] = [root_node]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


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
