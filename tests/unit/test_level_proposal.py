"""Pins brownfield level proposals: dense block rules warn, plain TODOs turn unlinked-todo off."""

from __future__ import annotations

import unittest

from topdown.core.report.level_proposal import propose_levels


class LevelProposalTests(unittest.TestCase):
    def test_dense_block_rule_proposed_warn(self) -> None:
        proposed = propose_levels({"CANON-01/order": 10}, 1.0, has_plain_todos=False)
        self.assertEqual(proposed, {"CANON-01/order": "warn"})

    def test_tier_tag_rule_is_never_proposed(self) -> None:
        counts = {"CANON-01/tier-tag": 960, "CANON-01/order": 10}
        proposed = propose_levels(counts, 1.0, has_plain_todos=False)
        self.assertEqual(proposed, {"CANON-01/order": "warn"})

    def test_sparse_rule_untouched(self) -> None:
        proposed = propose_levels({"CANON-01/order": 4}, 1.0, has_plain_todos=False)
        self.assertEqual(proposed, {})

    def test_density_exactly_at_threshold_is_untouched(self) -> None:
        proposed = propose_levels({"CANON-01/order": 5}, 1.0, has_plain_todos=False)
        self.assertEqual(proposed, {})

    def test_dense_warn_default_rule_is_untouched(self) -> None:
        proposed = propose_levels({"LLM-03/vague-name": 50}, 1.0, has_plain_todos=False)
        self.assertEqual(proposed, {})

    def test_plain_todos_turn_off_unlinked(self) -> None:
        proposed = propose_levels({}, 1.0, has_plain_todos=True)
        self.assertEqual(proposed, {"LLM-06/unlinked-todo": "off"})

    def test_no_code_lines_proposes_nothing_by_density(self) -> None:
        proposed = propose_levels({"CANON-01/order": 10}, 0.0, has_plain_todos=False)
        self.assertEqual(proposed, {})


if __name__ == "__main__":
    unittest.main()
