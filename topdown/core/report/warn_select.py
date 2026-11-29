"""Warn selection for hook and Stop output: one line per distinct warn rule, rarest first (pure)."""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.models import Violation, format_rule_label

MAX_WARN_RULES: int = 8


# [L2] Warn Lines: The First Finding Of Each Of The Rarest Rules, Then A Count Of Everything Hidden
def warn_lines(findings: Sequence[Violation], max_rules: int = MAX_WARN_RULES) -> list[str]:
    # Why: dict order is first-seen and sorted() is stable, so count-1 ties keep first-seen order.
    ranked = sorted(_groups(findings).values(), key=len)
    shown, rest = ranked[:max_rules], ranked[max_rules:]
    lines = [finding_line(group[0]) for group in shown]
    unprinted = [len(group) - 1 for group in shown] + [len(group) for group in rest]
    hidden = sum(unprinted)
    if hidden:
        rules = sum(1 for count in unprinted if count)
        warn_word = "warn" if hidden == 1 else "warns"
        rule_word = "rule" if rules == 1 else "rules"
        lines.append(f"+{hidden} more {warn_word} ({rules} {rule_word})")
    return lines


# [L3] Findings Grouped By Rule Label, Groups In First-Seen Order
def _groups(findings: Sequence[Violation]) -> dict[str, list[Violation]]:
    groups: dict[str, list[Violation]] = {}
    for entry in findings:
        groups.setdefault(format_rule_label(entry.rule, entry.category), []).append(entry)
    return groups


# [L3] `<level> path:line: [RULE/cat] message` For One Finding
def finding_line(entry: Violation) -> str:
    label = format_rule_label(entry.rule, entry.category)
    return f"{entry.level} {entry.path}:{entry.line}: {label} {entry.message}"
