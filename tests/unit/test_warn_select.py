"""Warn selection for hook and Stop output: one line per distinct warn rule, rarest first."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.warn_select import MAX_WARN_RULES, finding_line, warn_lines
from topdown.shell import stop_check
from topdown.shell.hook_report import tail_lines
from topdown.shell.stop_outcome import StopJudgement
from topdown.shell.trust import write_trust


def warn(line: int, rule: str, category: str) -> Violation:
    return Violation("a.py", line, rule, "msg", category=category, level="warn")


AUDIT_REPRO = (
    warn(2, "LLM-03", "single-char"),
    warn(3, "LLM-03", "single-char"),
    warn(5, "CANON-05", "complexity"),
    warn(9, "CANON-05", "recursion"),
    warn(12, "LLM-01", "trampoline"),
    warn(14, "LLM-03", "single-char"),
)


class TestWarnLines(unittest.TestCase):
    def test_audit_repro_rarest_rule_first(self) -> None:
        # Count-1 rules keep first-seen order (complexity, recursion, trampoline); the 3-finding
        # single-char rule comes last.
        expected = [
            finding_line(AUDIT_REPRO[2]),
            finding_line(AUDIT_REPRO[3]),
            finding_line(AUDIT_REPRO[4]),
            finding_line(AUDIT_REPRO[0]),
            "+2 more warns (1 rule)",
        ]
        self.assertEqual(warn_lines(AUDIT_REPRO), expected)

    def test_no_overflow_line_when_every_finding_shown(self) -> None:
        lines = warn_lines((warn(1, "LLM-03", "single-char"), warn(2, "LLM-01", "trampoline")))
        self.assertEqual(len(lines), 2)
        self.assertFalse(any(line.startswith("+") for line in lines))

    def test_cap_counts_hidden_rules_and_findings(self) -> None:
        ten_rules = [warn(line, "CANON-05", f"cat{line}") for line in range(1, 11)]
        pair = [warn(11, "LLM-03", "single-char"), warn(12, "LLM-03", "single-char")]
        findings = (*ten_rules, *pair)
        lines = warn_lines(findings, max_rules=8)
        self.assertEqual(lines[:8], [finding_line(entry) for entry in ten_rules[:8]])
        self.assertEqual(lines[8], "+4 more warns (3 rules)")
        self.assertEqual(len(lines), 9)
        self.assertEqual(8 + 4, len(findings))

    def test_singular_overflow(self) -> None:
        pair = (warn(1, "LLM-03", "single-char"), warn(2, "LLM-03", "single-char"))
        self.assertEqual(
            warn_lines(pair),
            [finding_line(pair[0]), "+1 more warn (1 rule)"],
        )

    def test_empty_input(self) -> None:
        self.assertEqual(warn_lines(()), [])

    def test_finding_line_format(self) -> None:
        entry = Violation("src/a.py", 4, "CANON-05", "m", category="recursion", level="warn")
        self.assertEqual(finding_line(entry), "warn src/a.py:4: [CANON-05/recursion] m")

    def test_mixed_levels_keep_prefix_and_count(self) -> None:
        block = Violation("a.py", 1, "CANON-01", "msg", category="fn-lines", level="block")
        nine = [warn(line, "LLM-01", f"rule{line}") for line in range(2, 11)]
        findings = (block, *nine)
        lines = warn_lines(findings)
        self.assertEqual(len(lines), MAX_WARN_RULES + 1)
        self.assertTrue(lines[0].startswith("block "))
        self.assertEqual(lines[-1], "+2 more warns (2 rules)")
        self.assertEqual(MAX_WARN_RULES + 2, len(findings))


class TestHookAndStopUseSelection(unittest.TestCase):
    def test_hook_tail_shows_every_rule(self) -> None:
        verdict = HookVerdict((), AUDIT_REPRO, ())
        lines = tail_lines(verdict, Path("a.py"))
        self.assertTrue(any("[CANON-05/recursion]" in line for line in lines))
        self.assertIn("+2 more warns (1 rule)", lines)


class StopShowsEveryRuleTests(GitRepoCase):
    def test_stop_message_shows_every_rule(self) -> None:
        self.write("topdown.toml", "require_tier_tags = false\n")
        self.write("a.py", "X = 1\n")
        self.commit_all()
        write_trust(self.root)
        self.write("b.py", "Y = 2\n")
        judgement = StopJudgement(HookVerdict((), AUDIT_REPRO, ()), (), "", 1)
        buffer = io.StringIO()
        payload = json.dumps({"cwd": str(self.root)})
        with (
            mock.patch("topdown.shell.stop_judge.judge_changed", return_value=(judgement, None)),
            contextlib.redirect_stdout(buffer),
        ):
            code = stop_check.run_stop_check(payload)
        self.assertEqual(code, 0)
        message = json.loads(buffer.getvalue())["systemMessage"]
        self.assertIn("[LLM-01/trampoline]", message)
        self.assertIn("+2 more warns (1 rule)", message)


if __name__ == "__main__":
    unittest.main()
