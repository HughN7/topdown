"""CANON-01 size bands: function body lines (function_lines) and module code lines (file_lines).

Function: over the band max is fn-lines (block); else over the band target is fn-target (warn).
Module: over the file_lines max is file-lines (warn); else over the target is file-target (warn).
Pure: no I/O.
"""

from __future__ import annotations

from topdown.core.bands import BandName, band_for
from topdown.core.config import TopdownConfig
from topdown.core.models import FunctionEntry, ParsedBlock, Violation
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

_OPENER_CHARS = b"{: \t\r"
_COMMENT_PREFIXES = ("//", "#", "/*")


# [L0] Band Findings For Every Function Unit: fn-lines Over The Max, Else fn-target Over The Target
def function_band_violations(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    in_test_file = is_test_path(block.file_path, config)
    found: list[Violation] = []
    for entry in (*block.top_functions, *block.member_functions):
        band_name: BandName = (
            "test_function_lines"
            if in_test_file or is_test_item(block, entry)
            else "function_lines"
        )
        band = band_for(config.thresholds.bands, band_name, block.spec.name)
        count = body_code_lines(block, entry)
        if count > band.max:
            message = _lines_message(entry.name, count, target=band.target, cap=band.max)
            found.append(_finding(block, entry, message=message, category="fn-lines"))
        elif count > band.target:
            message = _target_message(entry.name, count, band.target)
            found.append(_finding(block, entry, message=message, category="fn-target"))
    return found


# [L1] Body Code Lines Of One Unit: Non-Blank, Non-Comment Lines From The Body Start To The End
def body_code_lines(block: ParsedBlock, entry: FunctionEntry) -> int:
    body = entry.node.child_by_field_name("body")
    if body is None:
        return _code_line_count(
            block, first=entry.start_line + 1, last=entry.end_line, skipped=frozenset()
        )
    first = body.start_point[0] + 1
    skipped = _docstring_lines(block, body)
    rest = _code_line_count(block, first=first + 1, last=entry.end_line, skipped=skipped)
    return rest + (1 if _first_line_counts(block, body, first=first, skipped=skipped) else 0)


# [L2] The Body's First Line Counts Only When Code Follows Its Opener On That Line
def _first_line_counts(
    block: ParsedBlock, body: TreeSitterNode, *, first: int, skipped: frozenset[int]
) -> bool:
    if first in skipped or first in block.comment_lines:
        return False
    newline = block.source_bytes.find(b"\n", body.start_byte)
    tail = block.source_bytes[body.start_byte : None if newline < 0 else newline]
    text = tail.lstrip(_OPENER_CHARS).decode("utf-8", errors="replace").strip()
    return bool(text) and not text.startswith(_COMMENT_PREFIXES)


# [L2] Python Docstring Lines: The Body's First Statement When It Is A String Expression
def _docstring_lines(block: ParsedBlock, body: TreeSitterNode) -> frozenset[int]:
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


# [L2] Count Non-Blank, Non-Comment Lines In An Inclusive Line Range, Skipping Given Lines
def _code_line_count(block: ParsedBlock, *, first: int, last: int, skipped: frozenset[int]) -> int:
    lines = block.raw_lines
    return sum(
        1
        for line_no in range(first, min(last, len(lines)) + 1)
        if line_no not in skipped
        and line_no not in block.comment_lines
        and lines[line_no - 1].strip()
    )


# [L2] One Band Finding Attached To The Unit's Start Line
def _finding(block: ParsedBlock, entry: FunctionEntry, *, message: str, category: str) -> Violation:
    return Violation(block.file_path, entry.start_line, "CANON-01", message, category)


# [L3] fn-lines Copy (bands 1.6): Cap, Aim-For Target, Ordered Options, No Single-Use Splits
def _lines_message(name: str, count: int, *, target: int, cap: int) -> str:
    return (
        f"'{name}' is {count} body lines (cap {cap}). Aim for about {target}, not {cap - 1}. "
        "Try in order: (1) delete or simplify; (2) table or match instead of branches; "
        "(3) move one cohesive step of 8+ lines that has a domain name. "
        "Do not split into single-use pieces."
    )


# [L3] fn-target Copy (bands 1.6): Warn Only, Never Says Extract, Never Shows Headroom
def _target_message(name: str, count: int, target: int) -> str:
    return (
        f"'{name}' is {count} body lines (target {target}). Fine if it reads straight through. "
        "No change needed for this alone."
    )


# [L0] File Band Findings For One Module: file-lines Over The Max, Else file-target Over The Target
def file_band_violations(
    block: ParsedBlock, config: TopdownConfig
) -> tuple[list[Violation], frozenset[int]]:
    if is_test_path(block.file_path, config):
        return [], frozenset()
    code = _code_line_numbers(block)
    count = sum(1 for line_no in code if line_no not in block.cfg_test_lines)
    band = band_for(config.thresholds.bands, "file_lines", block.spec.name)
    if count > band.max:
        category, message = "file-lines", _file_lines_message(count, band.max)
    elif count > band.target:
        category, message = "file-target", _file_target_message(count, band.target)
    else:
        return [], frozenset()
    first_code_line = code[0] if code else len(block.raw_lines) + 1
    waived = _preamble_waivers(block, category, first_code_line)
    if waived:
        return [], waived
    return [Violation(block.file_path, 1, "CANON-01", message, category)], frozenset()


# [L1] Line Numbers Of Non-Blank, Non-Comment Lines In The Whole Module
def _code_line_numbers(block: ParsedBlock) -> list[int]:
    return [
        line_no
        for line_no, text in enumerate(block.raw_lines, start=1)
        if text.strip() and line_no not in block.comment_lines
    ]


# [L1] Reasoned Waiver Lines Above The First Code Line (CANON-01, Its Category Or A Wildcard)
def _preamble_waivers(block: ParsedBlock, category: str, first_code_line: int) -> frozenset[int]:
    key = f"CANON-01/{category}"
    return frozenset(
        line_no
        for line_no, directive in block.directives.items()
        if line_no < first_code_line
        and directive.has_reason
        and (directive.is_wildcard or "CANON-01" in directive.rules or key in directive.rules)
    )


# [L3] file-lines Copy: Over The Max, Split By Responsibility
def _file_lines_message(count: int, cap: int) -> str:
    return (
        f"Module has {count} code lines (over {cap}) -> split by responsibility: "
        'each module is one thing you can name without "and".'
    )


# [L3] file-target Copy: Warn Only, Never Says Extract, Never Shows Headroom
def _file_target_message(count: int, target: int) -> str:
    return (
        f"Module has {count} code lines (target {target}). "
        "Consider whether it holds more than one responsibility."
    )
