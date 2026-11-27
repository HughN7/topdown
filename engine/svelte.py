"""Native tree-sitter script extractor for Svelte Single File Components (.svelte)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from tree_sitter_language_pack import get_parser

from engine.specs import SVELTE_PARTIAL_SCOPE


class SvelteParseError(Exception):
    """Raised when a Svelte component or its script block cannot be parsed."""


@dataclass(frozen=True)
class SvelteScriptBlock:
    """Extracted Svelte <script> block padded to preserve original 1-based line and column offsets."""

    kind: Literal["instance", "module"]
    lang: Literal["javascript", "typescript"]
    padded_source: str
    start_line: int
    start_col: int


# [L1]
def extract_svelte_scripts(source: str, file_path: str) -> list[SvelteScriptBlock]:
    """Extract and validate instance/module script blocks from a Svelte component."""
    parser = get_parser("svelte")
    tree = parser.parse(source.encode("utf-8"))
    if tree.root_node.has_error:
        err_line = find_first_error_line(tree.root_node)
        raise SvelteParseError(f"{file_path}:{err_line}: Malformed Svelte syntax.")

    blocks: list[SvelteScriptBlock] = []
    seen_kinds: set[str] = set()
    for node in tree.root_node.children:
        if node.type != "script_element":
            continue
        block = build_script_block(node, file_path)
        if block.kind in seen_kinds:
            raise SvelteParseError(
                f"{file_path}:{block.start_line}: Duplicate {block.kind} <script> block in Svelte component."
            )
        seen_kinds.add(block.kind)
        blocks.append(block)
    return blocks


# [L1]
def extract_svelte_non_script_text(source: str) -> str:
    """Extract Svelte template markup text outside <script>, <style>, and HTML comments."""
    source_bytes = source.encode("utf-8")
    tree = get_parser("svelte").parse(source_bytes)
    parts = [
        source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        for node in tree.root_node.children
        if node.type not in {"script_element", "style_element", "comment"}
    ]
    return "\n".join(parts)


# [L2]
def build_script_block(script_node: Any, file_path: str) -> SvelteScriptBlock:
    """Build a coordinate-padded SvelteScriptBlock and validate its JS/TS syntax."""
    start_tag = next((child for child in script_node.children if child.type == "start_tag"), None)
    if start_tag is None:
        tag_line = int(script_node.start_point[0]) + 1
        raise SvelteParseError(f"{file_path}:{tag_line}: Malformed <script> start tag.")

    kind, lang = parse_script_tag_attrs(start_tag, file_path)
    raw_text_node = next((child for child in script_node.children if child.type == "raw_text"), None)
    if raw_text_node is not None:
        point = raw_text_node.start_point
        raw_text = raw_text_node.text.decode("utf-8", errors="replace")
    else:
        point = start_tag.end_point
        raw_text = ""

    start_line = int(point[0]) + 1
    start_col = int(point[1])
    padded_source = ("\n" * (start_line - 1)) + (" " * start_col) + raw_text
    script_tree = get_parser(lang).parse(padded_source.encode("utf-8"))
    if script_tree.root_node.has_error:
        err_line = find_first_error_line(script_tree.root_node)
        raise SvelteParseError(f"{file_path}:{err_line}: Syntax error in Svelte {lang} script.")
    return SvelteScriptBlock(
        kind=kind,
        lang=lang,
        padded_source=padded_source,
        start_line=start_line,
        start_col=start_col,
    )


# [L3]
def parse_script_tag_attrs(
    start_tag: Any,
    file_path: str,
) -> tuple[Literal["instance", "module"], Literal["javascript", "typescript"]]:
    """Parse kind and language attributes from a Svelte <script> start tag."""
    is_module = False
    has_lang_attr = False
    raw_lang: str | None = None
    attr_nodes = [child for child in start_tag.children if child.type == "attribute"]
    for attr in attr_nodes:
        name_node = next((child for child in attr.children if child.type == "attribute_name"), None)
        if name_node is None:
            continue
        attr_name = name_node.text.decode("utf-8", errors="replace").lower()
        quoted = next((child for child in attr.children if child.type == "quoted_attribute_value"), None)
        val_node = (
            next((child for child in quoted.children if child.type == "attribute_value"), None)
            if quoted is not None
            else next((child for child in attr.children if child.type == "attribute_value"), None)
        )
        attr_value: str | None = None
        if val_node is not None:
            attr_value = val_node.text.decode("utf-8", errors="replace")
        elif quoted is not None:
            attr_value = ""
        if attr_name == "module" or (attr_name == "context" and attr_value == "module"):
            is_module = True
        elif attr_name == "lang":
            has_lang_attr = True
            raw_lang = attr_value

    kind: Literal["instance", "module"] = "module" if is_module else "instance"
    if not has_lang_attr:
        return kind, "javascript"
    if raw_lang is None:
        tag_line = int(start_tag.start_point[0]) + 1
        raise SvelteParseError(
            f'{file_path}:{tag_line}: Unsupported valueless <script lang> attribute in Svelte component.'
        )
    normalized = raw_lang.strip().lower()
    if normalized in ("js", "javascript"):
        return kind, "javascript"
    if normalized in ("ts", "typescript"):
        return kind, "typescript"
    tag_line = int(start_tag.start_point[0]) + 1
    raise SvelteParseError(
        f'{file_path}:{tag_line}: Unsupported <script lang="{raw_lang}"> in Svelte component.'
    )


# [L3]
def find_first_error_line(root_node: Any) -> int:
    """Return the 1-based line number of the first syntax error or missing node."""
    stack: list[Any] = [root_node]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            return int(node.start_point[0]) + 1
        stack.extend(reversed(node.children))
    return int(root_node.start_point[0]) + 1
