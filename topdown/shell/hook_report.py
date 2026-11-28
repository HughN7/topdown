"""Hook violation analysis and capped report rendering (shell: reads the edited file)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation, format_rule_label
from topdown.core.rule_levels import has_blocking
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule, evaluate_parsed_file
from topdown.shell.grammar_probe import probe_grammar_facts

MAX_VIOLATION_LINES = 15
MAX_OUTLINE_LINES = 25
MAX_WARN_LINES = 3
BOUNDARY_RULE = "CANON-02"
OUTLINE_RULES = frozenset({"CANON-01", "LLM-08"})
GRAMMAR_FIX_HINT = "`topdown doctor`"  # every grammar failure message names the fix with this


# [L1] Parse Once, Evaluate Enabled Rules, And Print A Capped Report Only When A block Remains
def analyze_and_report(
    target: Path,
    config: TopdownConfig,
    rel_posix: str,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None,
    file_rules: Sequence[FileRule] | None,
) -> int:
    try:
        source = target.read_text(encoding="utf-8")
        parsed = build_parsed_file(source, rel_posix, str(target), probe_grammar_facts())
        if parsed.parse_errors and not parsed.blocks:
            print(unchecked_file_line(target, parsed.parse_errors[0]), file=sys.stderr)
            return 0
        for note in parsed.parse_errors:
            print(f"Topdown hook: {note}", file=sys.stderr)
        found = evaluate_parsed_file(parsed, config, block_rules=block_rules, file_rules=file_rules)
        shown = hook_findings(gate_violations(found, config))
        needs_outline = any(entry.rule in OUTLINE_RULES for entry in shown)
        outline_text = render_outline_block(parsed) if needs_outline else ""
    except Exception as exc:
        print(f"Topdown hook skipped ({target}): {exc}", file=sys.stderr)
        return 0
    if not shown:
        return 0
    body = format_violation_report(shown, outline_text)
    print(f"Topdown violations in {target}:\n{body}", file=sys.stderr)
    return 2


# [L3] Hook Line For A File With No Checkable Block: A Grammar Failure Is Loud (Edit Still Allowed)
def unchecked_file_line(target: Path, reason: str) -> str:
    if GRAMMAR_FIX_HINT in reason:
        return f"Topdown could not check {target}: {reason}"
    return f"Topdown hook skipped ({target}): {reason}"


# [L3] Findings The Hook Reports: Every block Finding Plus Up To MAX_WARN_LINES warn, Else None
def hook_findings(violations: Sequence[Violation]) -> list[Violation]:
    if not has_blocking(violations):
        return []
    blocks = [entry for entry in violations if entry.level == "block"]
    warns = [entry for entry in violations if entry.level == "warn"]
    return [*blocks, *warns[:MAX_WARN_LINES]]


# [L2] Format Capped Hook Violation Report
def format_violation_report(violations: Sequence[Violation], outline_text: str) -> str:
    raw_lines = [
        f"{entry.path}:{entry.line}: {format_rule_label(entry.rule, entry.category)}"
        f" {entry.message}"
        for entry in violations
    ]
    omitted = len(raw_lines) - MAX_VIOLATION_LINES
    note = f"... (+{omitted} more violations omitted; run checker directly for full output)"
    body = "\n".join(cap_lines(raw_lines, MAX_VIOLATION_LINES, note))
    if not outline_text:
        return body
    outline_lines = outline_text.rstrip("\r\n").splitlines()
    capped = cap_lines(outline_lines, MAX_OUTLINE_LINES, "... (truncated)")
    return f"{body}\nModule outline:\n" + "\n".join(capped)


# [L3] Drop CANON-02 Findings Unless Boundaries Were Declared (pure_dirs or exhaustive_dirs)
def gate_violations(violations: Sequence[Violation], config: TopdownConfig) -> list[Violation]:
    boundaries = config.boundaries
    if bool(boundaries.pure_dirs) or boundaries.exhaustive_dirs:
        return list(violations)
    return [entry for entry in violations if entry.rule != BOUNDARY_RULE]


# [L3] Render The Module Outline Lazily (Lane C owns core/report/outline; avoids a cli cycle)
def render_outline_block(parsed: ParsedFile) -> str:
    try:
        from topdown.core.report.outline import render_outline_text
    except ImportError:
        return ""
    return render_outline_text(parsed)


# [L3] Cap Output Lines
def cap_lines(lines: list[str], max_lines: int, overflow_line: str) -> list[str]:
    if len(lines) <= max_lines:
        return lines
    return [*lines[:max_lines], overflow_line]
