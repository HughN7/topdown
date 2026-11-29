"""CANON-01 size bands: function body lines (function_lines) and module code lines (file_lines).

Function/<module> units: over the max is fn-lines (block); else over the target is fn-target (warn).
Module: over the file_lines max is file-lines (warn); else over the target is file-target (warn).
Pure: no I/O.
"""

from __future__ import annotations

from topdown.core.bands import Band, BandName, band_for
from topdown.core.config import TopdownConfig
from topdown.core.ir.headers import directive_matches
from topdown.core.ir.zig_nodes import zig_returned_containers, zig_test_nodes
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import FunctionEntry, ParsedBlock, Violation
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

_OPENER_CHARS = b"{: \t\r"
_COMMENT_PREFIXES = ("//", "#", "/*")
MODULE_UNIT_NAME = "<module>"
MODULE_EXCLUDED_CHILDREN = frozenset({"assignment", "string"})
MODULE_DEFINITION_NODES = frozenset(
    {
        "function_declaration",
        "function_expression",
        "generator_function",
        "generator_function_declaration",
        "class",
        "class_declaration",
        "abstract_class_declaration",
        "interface_declaration",
    }
)


# [L0] Band Findings For Each Function Unit And The Module Unit: fn-lines Over Max, Else fn-target
def function_band_violations(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    in_test_file = is_test_path(block.file_path, config)
    found: list[Violation] = []
    tests = zig_test_entries(block)
    for entry in (*block.top_functions, *block.member_functions, *tests):
        band_name: BandName = (
            "test_function_lines"
            if in_test_file or entry in tests or is_test_item(block, entry)
            else "function_lines"
        )
        band = band_for(config.thresholds.bands, band_name, block.spec.name)
        count = body_code_lines(block, entry)
        verdict = _band_verdict(entry.name, count, band)
        if verdict is not None:
            category, message = verdict
            found.append(
                Violation(
                    block.file_path,
                    entry.start_line,
                    "CANON-01",
                    message,
                    category,
                    measure=count,
                )
            )
    found.extend(_module_findings(block, config, in_test_file=in_test_file))
    return found


# [L2] One Entry Per Zig `test "name" { }` Block, Named By Its Test Title
def zig_test_entries(block: ParsedBlock) -> list[FunctionEntry]:
    if block.spec.name != "zig":
        return []
    entries: list[FunctionEntry] = []
    for node in zig_test_nodes(block.root_node):
        title_node = next(
            (kid for kid in node.named_children if kid.type in {"string", "identifier"}), None
        )
        title = ""
        if title_node is not None:
            title = (title_node.text or b"").decode("utf-8", errors="replace")
        entries.append(
            FunctionEntry(
                name=f"test {title}",
                node=node,
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                outer_start_line=node.start_point[0] + 1,
            )
        )
    return entries


# [L1] The <module> Unit's Band Finding: Its Entry Statements Measured Against The Function Band
def _module_findings(
    block: ParsedBlock, config: TopdownConfig, *, in_test_file: bool
) -> list[Violation]:
    band_name: BandName = "test_function_lines" if in_test_file else "function_lines"
    band = band_for(config.thresholds.bands, band_name, block.spec.name)
    count, line = module_unit_lines(block, adapter_for(block.spec.name))
    verdict = _band_verdict(MODULE_UNIT_NAME, count, band)
    if verdict is None:
        return []
    category, message = verdict
    return [Violation(block.file_path, line, "CANON-01", message, category, measure=count)]


# [L1] Body Code Lines Of One Unit: Non-Blank, Non-Comment Lines From The Body Start To The End
def body_code_lines(block: ParsedBlock, entry: FunctionEntry) -> int:
    body = entry.node.child_by_field_name("body")
    if body is None:
        return _code_line_count(
            block, first=entry.start_line + 1, last=entry.end_line, skipped=frozenset()
        )
    first = body.start_point[0] + 1
    skipped = docstring_lines(block, body) | _returned_container_lines(entry)
    rest = _code_line_count(block, first=first + 1, last=entry.end_line, skipped=skipped)
    return rest + (1 if _first_line_counts(block, body, first=first, skipped=skipped) else 0)


# [L2] Zig Generic Fn: Lines Of The `return struct {...}` Body, Counted As The Container's Own
def _returned_container_lines(entry: FunctionEntry) -> frozenset[int]:
    lines: set[int] = set()
    for container in zig_returned_containers(entry.node):
        lines.update(range(container.start_point[0] + 2, container.end_point[0] + 2))
    return frozenset(lines)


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


# [L2] Count Non-Blank, Non-Comment Lines In An Inclusive Line Range, Skipping Given Lines
def _code_line_count(block: ParsedBlock, *, first: int, last: int, skipped: frozenset[int]) -> int:
    return sum(
        1
        for line_no in range(first, min(last, len(block.raw_lines)) + 1)
        if line_no not in skipped and _is_code_line(block, line_no)
    )


# [L2] The fn-lines Or fn-target Verdict For One Unit's Count Against Its Band (None When Within)
def _band_verdict(name: str, count: int, band: Band) -> tuple[str, str] | None:
    if count > band.max:
        return "fn-lines", _lines_message(name, count, target=band.target, cap=band.max)
    if count > band.target:
        return "fn-target", _target_message(name, count, band.target)
    return None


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


# [L2] The Module Unit's Code Lines And First Line: Non-Blank, Non-Comment Lines Under It
def module_unit_lines(block: ParsedBlock, adapter: LanguageAdapter) -> tuple[int, int]:
    row_set: set[int] = set()
    for node in module_entry_statements(block, adapter):
        row_set.update(range(node.start_point[0] + 1, node.end_point[0] + 2))
    rows = sorted(row_set)
    count = sum(1 for line_no in rows if _is_code_line(block, line_no))
    return count, (rows[0] if rows else 1)


# [L3] Top-Level Statements That Make Up The Module Unit (Defs, Imports, Assignments Left Out)
def module_entry_statements(block: ParsedBlock, adapter: LanguageAdapter) -> list[TreeSitterNode]:
    kept: list[TreeSitterNode] = []
    for node in block.root_node.named_children:
        if node.type not in adapter.entry_statement_nodes:
            continue
        first = node.named_children[0].type if node.named_children else None
        if node.type == "expression_statement" and first in MODULE_EXCLUDED_CHILDREN:
            continue
        exported_default = any(kid.type == "default" for kid in node.children)
        if node.type == "export_statement" and (
            not exported_default or first in MODULE_DEFINITION_NODES
        ):
            continue
        kept.append(node)
    return kept


# [L3] True When A Line Holds Code: Not Blank And Not A Comment Line
def _is_code_line(block: ParsedBlock, line_no: int) -> bool:
    return line_no not in block.comment_lines and bool(block.raw_lines[line_no - 1].strip())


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
    finding = Violation(block.file_path, 1, "CANON-01", message, category, measure=count)
    return [finding], frozenset()


# [L1] Line Numbers Of Non-Blank, Non-Comment Lines In The Whole Module
def _code_line_numbers(block: ParsedBlock) -> list[int]:
    return [
        line_no
        for line_no, text in enumerate(block.raw_lines, start=1)
        if text.strip() and line_no not in block.comment_lines
    ]


# [L1] Reasoned Waiver Lines Above The First Code Line That Cover This Finding (Shared Matching)
def _preamble_waivers(block: ParsedBlock, category: str, first_code_line: int) -> frozenset[int]:
    return frozenset(
        line_no
        for line_no, directive in block.directives.items()
        if line_no < first_code_line and directive_matches("CANON-01", category, directive)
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
