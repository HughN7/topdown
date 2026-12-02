"""Body code lines of one unit (non-blank, non-comment) and the line numbers behind the count.

Shared by the CANON-01 size bands and by every rule that measures a body. Pure: no I/O.
"""

from __future__ import annotations

from topdown.core.ir.zig_nodes import zig_returned_containers
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.ts_node import TreeSitterNode

_OPENER_CHARS = b"{: \t\r"
_COMMENT_PREFIXES = ("//", "#", "/*")


# [L0] Body Code Lines Of One Unit: Non-Blank, Non-Comment Lines From The Body Start To The End
def body_code_lines(block: ParsedBlock, entry: FunctionEntry) -> int:
    return len(body_line_set(block, entry))


# [L1] The Line Numbers Behind body_code_lines
def body_line_set(block: ParsedBlock, entry: FunctionEntry) -> frozenset[int]:
    body = entry.node.child_by_field_name("body")
    if body is None:
        return _code_lines(
            block, first=entry.start_line + 1, last=entry.end_line, skipped=frozenset()
        )
    first = body.start_point[0] + 1
    skipped = docstring_lines(block, body) | _returned_container_lines(entry)
    rest = _code_lines(block, first=first + 1, last=entry.end_line, skipped=skipped)
    return rest | (
        {first} if _first_line_counts(block, body, first=first, skipped=skipped) else set()
    )


# [L3] Zig Generic Fn: Lines Of The `return struct {...}` Body, Counted As The Container's Own
def _returned_container_lines(entry: FunctionEntry) -> frozenset[int]:
    lines: set[int] = set()
    for container in zig_returned_containers(entry.node):
        lines.update(range(container.start_point[0] + 2, container.end_point[0] + 2))
    return frozenset(lines)


# [L3] The Body's First Line Counts Only When Code Follows Its Opener On That Line
def _first_line_counts(
    block: ParsedBlock, body: TreeSitterNode, *, first: int, skipped: frozenset[int]
) -> bool:
    if first in skipped or first in block.comment_lines:
        return False
    newline = block.source_bytes.find(b"\n", body.start_byte)
    tail = block.source_bytes[body.start_byte : None if newline < 0 else newline]
    text = tail.lstrip(_OPENER_CHARS).decode("utf-8", errors="replace").strip()
    return bool(text) and not text.startswith(_COMMENT_PREFIXES)


# [L3] Python Docstring Lines: The Body's First Statement When It Is A String Expression
def docstring_lines(block: ParsedBlock, body: TreeSitterNode) -> frozenset[int]:
    if block.spec.name != "python":
        return frozenset()
    statements = [kid for kid in body.named_children if kid.type != "comment"]
    if not statements or statements[0].type != "expression_statement":
        return frozenset()
    strings = [kid for kid in statements[0].named_children if kid.type == "string"]
    if not strings:
        return frozenset()
    doc = strings[0]
    return frozenset(range(doc.start_point[0] + 1, doc.end_point[0] + 2))


# [L2] Non-Blank, Non-Comment Line Numbers In An Inclusive Range, Skipping Given Lines
def _code_lines(
    block: ParsedBlock, *, first: int, last: int, skipped: frozenset[int]
) -> frozenset[int]:
    return frozenset(
        line_no
        for line_no in range(first, min(last, len(block.raw_lines)) + 1)
        if line_no not in skipped and is_code_line(block, line_no)
    )


# [L3] True When A Line Holds Code: Not Blank And Not A Comment Line
def is_code_line(block: ParsedBlock, line_no: int) -> bool:
    return line_no not in block.comment_lines and bool(block.raw_lines[line_no - 1].strip())
