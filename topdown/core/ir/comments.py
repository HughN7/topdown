"""Comment lexing from the CST: standalone comment lines and topdown-ignore directives."""

from __future__ import annotations

import re

from topdown.core.ir.nodes import node_text
from topdown.core.models import IgnoreDirective
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

IGNORE_PATTERN = re.compile(r"topdown-ignore(?:\((.*)\))?")
REASON_PATTERN = re.compile(r"""reason\s*=\s*(?:"([^"]+)"|'([^']+)')""")
MIN_REASON_WORDS = 3
RULE_ID_PATTERN = re.compile(r"\b(?:CANON|LLM)-\d{2}(?:/[a-z0-9-]+)?(?![/\w-])")
# [entry] is the outer-layer tag; [L0] is accepted as a legacy alias.
TIER_TAG_PATTERN = re.compile(r"^\s*(?:#|/{2,3})\s*\[(entry|L0)\](?:\s|:|$)")
# Lookalikes of [entry]: retired [L1]-[L9], [T0]-[T3], [l0]-[l3], and wrong-case/padded variants.
TAG_LOOKALIKE_PATTERN = re.compile(
    r"^\s*(?:#|/{2,3})\s*(\[(?!entry\]|L0\])\s*(?:L[0-9]|T[0-3]|l[0-3]|[Ee][Nn][Tt][Rr][Yy])\s*\])(?:\s|:|$)"
)


# Extract Waiver Directives Keyed By 1-Based Line
def extract_ignore_directives(
    root_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> dict[int, IgnoreDirective]:
    directives: dict[int, IgnoreDirective] = {}
    for node in _comment_nodes(root_node, spec):
        text = node_text(source_bytes, node)
        match = IGNORE_PATTERN.search(text) if text.lstrip().startswith(("#", "//")) else None
        if match is None:
            continue
        line_no = node.start_point[0] + 1
        directives[line_no] = _directive_from_match(line_no, match.group(1) or "")
    return directives


# Collect Line-Comment Lines And Whole-Line Comment Lines
def collect_comment_lines(
    root_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> tuple[frozenset[int], frozenset[int]]:
    blanked = bytearray(source_bytes)
    line_comments: set[int] = set()
    all_comments: set[int] = set()
    for node in _comment_nodes(root_node, spec):
        start_ln, end_ln = node.start_point[0] + 1, node.end_point[0] + 1
        if node_text(source_bytes, node).lstrip().startswith(("#", "//")):
            line_comments.add(start_ln)
        all_comments.update(range(start_ln, end_ln + 1))
        span = source_bytes[node.start_byte : node.end_byte]
        blanked[node.start_byte : node.end_byte] = bytes(10 if byte == 10 else 32 for byte in span)
    cleaned = blanked.decode("utf-8", errors="replace").split("\n")
    standalone = {
        ln for ln in all_comments if 1 <= ln <= len(cleaned) and not cleaned[ln - 1].strip()
    }
    return frozenset(line_comments & standalone), frozenset(standalone)


# Build One Directive From Its Parenthesised Argument Text
def _directive_from_match(line_no: int, inner: str) -> IgnoreDirective:
    rule_text = REASON_PATTERN.sub("", inner)
    return IgnoreDirective(
        line=line_no,
        rules=frozenset(RULE_ID_PATTERN.findall(rule_text)),
        has_reason=_reason_word_count(reason_text(inner)) >= MIN_REASON_WORDS,
        is_wildcard=not rule_text.strip(" ,"),
    )


# Text Of The First reason="..." Or reason='...' Argument, Empty When Absent
def reason_text(inner: str) -> str:
    match = REASON_PATTERN.search(inner)
    if match is None:
        return ""
    return match.group(1) or match.group(2) or ""


# Count Whitespace-Separated Reason Tokens That Carry A Letter Or Digit
def _reason_word_count(text: str) -> int:
    count = 0
    for token in text.split():
        if any(ch.isalnum() for ch in token):
            count += 1
    return count


# Walk The CST And Return Comment Nodes
def _comment_nodes(root_node: TreeSitterNode, spec: LanguageSpec) -> tuple[TreeSitterNode, ...]:
    found: list[TreeSitterNode] = []
    stack: list[TreeSitterNode] = [root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.type in spec.comment_nodes:
            found.append(node)
    return tuple(found)
