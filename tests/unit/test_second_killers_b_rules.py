"""Second killers for the rule-engine mutants: call cycles, tag look-alikes, loop names, audit."""

from __future__ import annotations

import unittest

from tests.unit._oracle import TIER_TAGS_TOML, check_source
from topdown.core.audit.moves import LOOP_NAMES_LOOSENED, config_moves
from topdown.core.config import ThresholdConfig, TopdownConfig

SLASH_PAIR = (
    "{comment}\nfunction entry() {{ return helper(); }}\nfunction helper() {{ return 1; }}\n"
)
THREE_CYCLE = (
    "def first(count):\n    return second(count)\n\n\n"
    "# [L0]\ndef second(count):\n    return third(count)\n\n\n"
    "def third(count):\n    return first(count)\n"
)
TS_THREE_CLAUSE = (
    "export function run(size: number): number {\n  let total = 0;\n"
    "  for (let i = 0; i < size; i++) { let k = i; total += k; }\n  return total;\n}\n"
)


def _lookalikes(found: list) -> list:
    return [item for item in found if item.category == "tag-lookalike"]


def _loop_names(source: str, path: str, toml_text: str) -> list[str]:
    found = check_source(source, path, toml_text)
    return sorted(
        item.message.split("'")[1]
        for item in found
        if (item.rule, item.category) == ("LLM-03", "single-char")
    )


class CallCycleTests(unittest.TestCase):
    def test_a_three_function_cycle_is_not_an_l0_caller_finding(self) -> None:
        found = check_source(THREE_CYCLE, "pkg/mod.py", None)
        self.assertEqual([item for item in found if item.category == "l0-caller"], [])


class TagLookalikeTests(unittest.TestCase):
    def test_typescript_comments_with_tags_four_to_nine_are_not_lookalikes(self) -> None:
        for comment in ("// [T5]", "// [T8]"):
            with self.subTest(comment=comment):
                source = SLASH_PAIR.format(comment=comment)
                self.assertEqual(_lookalikes(check_source(source, "src/mod.ts", None)), [])

    def test_required_tags_report_a_nested_lookalike_once_as_missing_tag(self) -> None:
        source = "# [L5]\ndef entry():\n    return helper()\n\n\ndef helper():\n    return 1\n"
        found = check_source(source, "pkg/mod.py", TIER_TAGS_TOML)
        self.assertEqual(_lookalikes(found), [])
        mentions = [item for item in found if "'[L5]'" in item.message]
        self.assertEqual(len(mentions), 1, [item.message for item in mentions])


class LoopNameScopeTests(unittest.TestCase):
    def test_k_declared_in_a_three_clause_loop_body_stays_flagged(self) -> None:
        # The loop header declares i; k is a body variable and must not pass as a header name.
        allow = "[thresholds]\nallow_loop_index_names = true\n"
        self.assertEqual(_loop_names(TS_THREE_CLAUSE, "a.ts", allow), ["k"])


class AuditLooseningTests(unittest.TestCase):
    def test_config_moves_reports_the_loop_name_loosening_only_when_loosened(self) -> None:
        strict = TopdownConfig()
        loose = TopdownConfig(thresholds=ThresholdConfig(allow_loop_index_names=True))
        moves = config_moves(strict, loose, None, None)
        self.assertIn(LOOP_NAMES_LOOSENED, [move.detail for move in moves])
        tightened = config_moves(loose, strict, None, None)
        self.assertNotIn(LOOP_NAMES_LOOSENED, [move.detail for move in tightened])


if __name__ == "__main__":
    unittest.main()
