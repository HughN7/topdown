"""Svelte single-file-component script and markup extraction over one outer tree-sitter parse."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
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
# Bare-ampersand pre-pass: byte values the scanner compares against, and the grammar-safe filler.
AMP_FILLER = ord(" ")
_AMP, _ESCAPE, _NEWLINE, _SLASH = ord("&"), ord("\\"), ord("\n"), ord("/")
_BRACE_OPEN, _BRACE_CLOSE, _TAG_CLOSE, _BACKTICK = ord("{"), ord("}"), ord(">"), ord("`")
_ATTR_QUOTES = frozenset(b"\"'")
_JS_QUOTES = frozenset(b"\"'`")
_TAG_OPENER = re.compile(rb"</?[A-Za-z]|<!")
_START_TAG_NAME = re.compile(rb"<([A-Za-z][A-Za-z0-9:.-]*)")
_CHAR_REF = re.compile(rb"&(?:[A-Za-z][A-Za-z0-9]*|#[0-9]+|#[xX][0-9A-Fa-f]+);")
_RAW_CLOSE = {
    b"script": re.compile(rb"</script[\s>]", re.IGNORECASE),
    b"style": re.compile(rb"</style[\s>]", re.IGNORECASE),
}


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
    root = parser.parse(neutralise_bare_ampersands(source_bytes)).root_node
    script_line, markup_line = _classify_error_lines(root)
    if script_line is not None:
        raise SvelteParseError(f"{file_path}:{script_line}: Malformed Svelte syntax.")
    blocks: list[SvelteScriptBlock] = []
    for node in root.children:
        if node.type == "script_element":
            blocks.append(_build_script_block(node, file_path, source_bytes))
    _reject_duplicate_kinds(blocks, file_path)
    markup_nodes = [node for node in root.children if node.type not in NON_SCRIPT_SKIPPED]
    markup = "\n".join(node_text(source_bytes, node) for node in markup_nodes)
    return SvelteComponent(tuple(blocks), markup if blocks else "", markup_line)


# Where the bare-ampersand scanner is. `back` is the mode a brace expression returns to, `depth`
# its brace depth, `quote` the open quote (attribute value or JS string), `tag` the lowercased name
# of the start tag being read (script and style then take raw text).
_Mode = Literal["text", "tag", "quoted", "expr", "js", "raw", "comment"]


@dataclass(frozen=True)
class _FillState:
    mode: _Mode
    back: _Mode = "text"
    depth: int = 0
    quote: int = 0
    tag: bytes = b""


_Step = tuple[int, _FillState]


# [L1] Fill Each Bare "&" In Markup Text With A Space: The Grammar Rejects "A & B" But Accepts The
# Rest; Length Is Unchanged, So Every Byte Offset, Line And Column Still Maps To The Original
def neutralise_bare_ampersands(source: bytes) -> bytes:
    out = bytearray(source)
    state = _FillState(mode="text")
    pos = 0
    while pos < len(source):
        pos, state = _STEPS[state.mode](source, pos, state, out)
    return bytes(out)


# [L2] Markup Text: A Comment, A Tag, A Brace Expression, Or A Bare "&" (Not Starting A Char Ref)
def _text_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    if source.startswith(b"<!--", pos):
        return pos + 4, _FillState(mode="comment")
    if _TAG_OPENER.match(source, pos):
        match = _START_TAG_NAME.match(source, pos)
        name = match.group(1).lower() if match else b""
        return pos + 1, _FillState(mode="tag", tag=name)
    if source[pos] == _BRACE_OPEN:
        return pos + 1, _FillState(mode="expr", back="text", depth=1)
    if source[pos] == _AMP and _CHAR_REF.match(source, pos) is None:
        out[pos] = AMP_FILLER
    return pos + 1, state


# [L2] Inside A Tag: ">" Ends It (script and style then read raw text); Quotes And Braces Nest
def _tag_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    char = source[pos]
    if char == _TAG_CLOSE:
        if state.tag in _RAW_CLOSE and source[pos - 1] != _SLASH:
            return pos + 1, replace(state, mode="raw")
        return pos + 1, _FillState(mode="text")
    if char in _ATTR_QUOTES:
        return pos + 1, replace(state, mode="quoted", quote=char)
    if char == _BRACE_OPEN:
        return pos + 1, replace(state, mode="expr", back="tag", depth=1)
    return pos + 1, state


# [L2] Quoted Attribute Value: Ends At Its Quote; A Brace Expression Inside Is Stepped Over
def _quoted_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    char = source[pos]
    if char == state.quote:
        return pos + 1, replace(state, mode="tag", quote=0)
    if char == _BRACE_OPEN:
        return pos + 1, replace(state, mode="expr", back="quoted", depth=1)
    return pos + 1, state


# [L2] Brace Expression: Counts Braces Outside JS Strings; Its Close Returns To The Opening Mode
def _expr_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    char = source[pos]
    if char in _JS_QUOTES:
        return pos + 1, replace(state, mode="js", quote=char)
    if char == _BRACE_OPEN:
        return pos + 1, replace(state, depth=state.depth + 1)
    if char == _BRACE_CLOSE and state.depth == 1:
        return pos + 1, replace(state, mode=state.back, depth=0)
    if char == _BRACE_CLOSE:
        return pos + 1, replace(state, depth=state.depth - 1)
    return pos + 1, state


# [L2] JS String Inside An Expression: Ends At Its Quote; A Plain Quote Also Ends At A Newline
def _js_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    char = source[pos]
    if char == _ESCAPE:
        return pos + 2, state
    ends_at_newline = char == _NEWLINE and state.quote != _BACKTICK
    if char == state.quote or ends_at_newline:
        return pos + 1, replace(state, mode="expr", quote=0)
    return pos + 1, state


# [L2] script/style Raw Text: Jumps To The End Tag, Which The Markup Step Then Reads As A Tag
def _raw_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    close = _RAW_CLOSE[state.tag].search(source, pos)
    if close is None:
        return len(source), state
    return close.start(), _FillState(mode="text")


# [L2] HTML Comment: Ends After Its "-->"; An Unterminated Comment Runs To The End
def _comment_step(source: bytes, pos: int, state: _FillState, out: bytearray) -> _Step:
    if source.startswith(b"-->", pos):
        return pos + 3, _FillState(mode="text")
    return pos + 1, state


_STEPS: dict[_Mode, Callable[[bytes, int, _FillState, bytearray], _Step]] = {
    "text": _text_step,
    "tag": _tag_step,
    "quoted": _quoted_step,
    "expr": _expr_step,
    "js": _js_step,
    "raw": _raw_step,
    "comment": _comment_step,
}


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
def _build_script_block(
    script_node: TreeSitterNode, file_path: str, source_bytes: bytes
) -> SvelteScriptBlock:
    start_tag = first_child(script_node, "start_tag")
    if start_tag is None:
        line = script_node.start_point[0] + 1
        raise SvelteParseError(f"{file_path}:{line}: Malformed <script> start tag.")
    kind, lang = _script_kind_and_lang(start_tag, file_path)
    raw_node = first_child(script_node, "raw_text")
    point = raw_node.start_point if raw_node is not None else start_tag.end_point
    # Sliced from the original bytes: the parse ran on the filled copy, which differs only in markup
    raw_text = node_text(source_bytes, raw_node) if raw_node is not None else ""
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
