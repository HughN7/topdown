"""Hook violation analysis and capped report rendering (shell: reads the edited file)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation, format_rule_label
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule, evaluate_parsed_file
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_diff import judge_edit

MAX_VIOLATION_LINES = 15
MAX_OUTLINE_LINES = 25
MAX_WARN_LINES = 3
MAX_PER_RULE = 3
OVERFLOW = "... (+more violations omitted; run checker directly for full output)"
JOINER = chr(10)
CR_LF = chr(13) + chr(10)
OUTLINE_RULES = frozenset({"CANON-01", "LLM-08"})
OUTLINE_PHASE = "outline"
PARTIAL_NOTICE = "Topdown hook: partial, budget {budget} ms exceeded; skipped: {phases}."


class HookOutcome(NamedTuple):
    code: int
    context: str


# [L0] Parse Once, Judge Against HEAD, Print A Capped Report Only When A New block Remains
def analyze_and_report(
    target: Path,
    config: TopdownConfig,
    rel_posix: str,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None,
    file_rules: Sequence[FileRule] | None,
) -> HookOutcome:
    deadline = Deadline(monotonic(), config.hook.budget_ms / 1000)
    try:
        source = target.read_text(encoding="utf-8")
        parsed = build_parsed_file(source, rel_posix, str(target), probe_grammar_facts())
        if parsed.parse_errors and not parsed.blocks:
            return unchecked_outcome(target, parsed.parse_errors[0])
        for note in parsed.parse_errors:
            print(f"Topdown hook: {note}", file=sys.stderr)
        found = evaluate_parsed_file(parsed, config, block_rules=block_rules, file_rules=file_rules)
        verdict = judge_edit(
            target,
            parsed,
            found,
            config,
            block_rules=block_rules,
            file_rules=file_rules,
            deadline=deadline,
        )
        outline_text, outline_skipped = _outline_for(parsed, verdict, deadline)
    except Exception as exc:
        return unchecked_outcome(target, str(exc))
    skipped = (*verdict.skipped, *outline_skipped)
    if skipped:
        print(partial_notice(config.hook.budget_ms, skipped), file=sys.stderr)
    if not verdict.blocking:
        return HookOutcome(0, context_text(verdict, target))
    print(blocking_report(verdict, target, outline_text), file=sys.stderr)
    return HookOutcome(2, "")


# [L1] Module Outline For A Blocking Verdict; Over Budget It Is Skipped And Named As Skipped
def _outline_for(
    parsed: ParsedFile, verdict: HookVerdict, deadline: Deadline
) -> tuple[str, tuple[str, ...]]:
    if not any(entry.rule in OUTLINE_RULES for entry in verdict.blocking):
        return "", ()
    if expired(deadline, monotonic()):
        return "", (OUTLINE_PHASE,)
    return render_outline_block(parsed), ()


# [L3] Stderr Line Naming The Phases The Time Budget Cut Short
def partial_notice(budget_ms: int, skipped: Sequence[str]) -> str:
    return PARTIAL_NOTICE.format(budget=budget_ms, phases=", ".join(skipped))


# [L3] A File That Could Not Be Checked Is Loud: stderr Line Plus Agent Context (Edit Allowed)
def unchecked_outcome(target: Path, reason: str) -> HookOutcome:
    line = f"could not check {target}: {reason}"
    print(f"Topdown {line}", file=sys.stderr)
    return HookOutcome(0, line)


# [L1] Stderr Report For A Blocking Edit: Topline, New Findings, Warns, Pre-Existing Count, Outline
def blocking_report(verdict: HookVerdict, target: Path, outline_text: str) -> str:
    lines = [f"Topdown violations in {target}:"]
    lines.extend(cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW))
    lines.extend(tail_lines(verdict, target))
    if outline_text:
        outline_lines = outline_text.rstrip(CR_LF).splitlines()
        lines.append("Module outline:")
        lines.extend(cap_lines(outline_lines, MAX_OUTLINE_LINES, "... (truncated)"))
    return JOINER.join(lines)


# [L1] Non-Blocking Text For The Agent: Context Lines First, Then Pre-Existing Count And Notices
def context_text(verdict: HookVerdict, target: Path) -> str:
    return JOINER.join(tail_lines(verdict, target))


# [L2] Up To MAX_WARN_LINES Context Lines, The Pre-Existing Count Line, And Notices
def tail_lines(verdict: HookVerdict, target: Path) -> list[str]:
    lines = per_rule_lines(verdict.context)[:MAX_WARN_LINES]
    if verdict.preexisting:
        lines.append(
            f"{verdict.preexisting} pre-existing findings in this file not shown; "
            f'run "topdown check {target}".'
        )
    return [*lines, *verdict.notices]


# [L3] `<level> path:line: [RULE/cat] message` Lines, Level Per Finding, Capped Per Rule Key
def per_rule_lines(findings: Sequence[Violation]) -> list[str]:
    lines: list[str] = []
    shown: dict[str, int] = {}
    for entry in findings:
        label = format_rule_label(entry.rule, entry.category)
        shown[label] = shown.get(label, 0) + 1
        if shown[label] <= MAX_PER_RULE:
            lines.append(f"{entry.level} {entry.path}:{entry.line}: {label} {entry.message}")
    for label, count in shown.items():
        if count > MAX_PER_RULE:
            lines.append(f"{label} +{count - MAX_PER_RULE} more of the same")
    return lines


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
