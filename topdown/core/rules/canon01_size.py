"""CANON-01 size bands: function body lines (function_lines) and module code lines (file_lines).

Function/<module> units: over the max is fn-lines (block); else over the target is fn-target (warn).
Module: over the file_lines max is file-lines (warn); else over the target is file-target (warn).
Pure: no I/O.
"""

from __future__ import annotations

from topdown.core.bands import Band, BandName, band_for
from topdown.core.config import TopdownConfig
from topdown.core.ir.headers import directive_matches
from topdown.core.ir.registration_units import RegistrationUnit, registration_units, unstable_note
from topdown.core.ir.zig_nodes import zig_test_nodes
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import FunctionEntry, ParsedBlock, Violation
from topdown.core.rules.body_lines import (
    body_code_lines as body_code_lines,
)
from topdown.core.rules.body_lines import (
    body_line_set,
    is_code_line,
)
from topdown.core.rules.body_lines import docstring_lines as docstring_lines
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

MODULE_UNIT_NAME = "<module>"
FN_LINES_MESSAGE = (
    "'{name}' is {count} body lines (cap {cap}). Aim for about {target}, not {below_cap}. "
    "Try in order: (1) delete or simplify; (2) table or match instead of branches; "
    "(3) move one cohesive step of 8+ lines that has a domain name. "
    "Do not split into single-use pieces."
)
FN_TARGET_MESSAGE = (
    "'{name}' is {count} body lines (target {target}). Fine if it reads straight through. "
    "No change needed for this alone."
)
FILE_LINES_MESSAGE = (
    "Module has {count} code lines (over {cap}) -> split by responsibility: "
    'each module is one thing you can name without "and".'
)
FILE_TARGET_MESSAGE = (
    "Module has {count} code lines (target {target}). "
    "Consider whether it holds more than one responsibility."
)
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
        count = len(body_line_set(block, entry))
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
    owned = registration_own_lines(block) if in_test_file else ()
    found.extend(_registration_findings(block, config, owned))
    claimed = frozenset().union(*(lines for _, lines in owned))
    found.extend(_module_findings(block, config, in_test_file=in_test_file, claimed=claimed))
    return found


# [L1] Each Registration Callback's Own Code Lines: Its Body Minus Nested Registration Callbacks
def registration_own_lines(
    block: ParsedBlock,
) -> tuple[tuple[RegistrationUnit, frozenset[int]], ...]:
    units = registration_units(block)
    entries = [
        FunctionEntry(unit.symbol, unit.node, unit.start_line, unit.end_line) for unit in units
    ]
    bodies = [body_line_set(block, entry) for entry in entries]
    nested: dict[int, set[int]] = {}
    for unit, body in zip(units, bodies, strict=True):
        nested.setdefault(unit.parent, set()).update(body)
    return tuple(
        (unit, body - nested.get(index, set()))
        for index, (unit, body) in enumerate(zip(units, bodies, strict=True))
    )


# [L1] fn-lines / fn-target Findings For Registration Callbacks, Reported At The Callback Line
def _registration_findings(
    block: ParsedBlock,
    config: TopdownConfig,
    owned: tuple[tuple[RegistrationUnit, frozenset[int]], ...],
) -> list[Violation]:
    band = band_for(config.thresholds.bands, "test_function_lines", block.spec.name)
    found: list[Violation] = []
    for unit, lines in owned:
        verdict = _band_verdict(unit.symbol, len(lines), band)
        if verdict is None:
            continue
        category, message = verdict
        found.append(
            Violation(
                block.file_path,
                unit.start_line,
                "CANON-01",
                message + unstable_note(unit),
                category,
                measure=len(lines),
            )
        )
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
    block: ParsedBlock, config: TopdownConfig, *, in_test_file: bool, claimed: frozenset[int]
) -> list[Violation]:
    band_name: BandName = "test_function_lines" if in_test_file else "function_lines"
    band = band_for(config.thresholds.bands, band_name, block.spec.name)
    count, line = module_unit_lines(block, adapter_for(block.spec.name), claimed)
    verdict = _band_verdict(MODULE_UNIT_NAME, count, band)
    if verdict is None:
        return []
    category, message = verdict
    return [Violation(block.file_path, line, "CANON-01", message, category, measure=count)]


# [L2] The fn-lines Or fn-target Verdict For One Unit's Count Against Its Band (None When Within)
def _band_verdict(name: str, count: int, band: Band) -> tuple[str, str] | None:
    if count > band.max:
        message = FN_LINES_MESSAGE.format(
            name=name, count=count, cap=band.max, target=band.target, below_cap=band.max - 1
        )
        return "fn-lines", message
    if count > band.target:
        return "fn-target", FN_TARGET_MESSAGE.format(name=name, count=count, target=band.target)
    return None


# [L2] The Module Unit's Code Lines And First Line: Non-Blank, Non-Comment Lines Under It
def module_unit_lines(
    block: ParsedBlock, adapter: LanguageAdapter, claimed: frozenset[int] = frozenset()
) -> tuple[int, int]:
    row_set: set[int] = set()
    for node in module_entry_statements(block, adapter):
        row_set.update(range(node.start_point[0] + 1, node.end_point[0] + 2))
    rows = sorted(row_set)
    count = sum(1 for line_no in rows if line_no not in claimed and is_code_line(block, line_no))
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
        category, message = "file-lines", FILE_LINES_MESSAGE.format(count=count, cap=band.max)
    elif count > band.target:
        category, message = (
            "file-target",
            FILE_TARGET_MESSAGE.format(count=count, target=band.target),
        )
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
