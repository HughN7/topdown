"""Pins block/warn/off rule levels in [rules], boolean back-compat, and config set (Task 0.2)."""

from __future__ import annotations

import unittest
from dataclasses import replace
from typing import Literal
from unittest import mock

from topdown.core.config import load_config_from_toml, mutate_rule_config
from topdown.core.models import Violation
from topdown.core.rule_levels import apply_levels, has_blocking, promote_strict, rule_level
from topdown.core.rule_table import ROWS_BY_KEY


class RuleLevelTests(unittest.TestCase):
    def test_string_levels_parse(self) -> None:
        cfg, err = load_config_from_toml('[rules]\n"LLM-03/vague-name" = "block"\n', "/r")
        self.assertIsNone(err)
        self.assertEqual(rule_level("LLM-03", "vague-name", cfg.rules.overrides), "block")

    def test_booleans_still_read(self) -> None:
        cfg, _ = load_config_from_toml('[rules]\n"LLM-03" = false\n', "/r")
        self.assertEqual(rule_level("LLM-03", "single-char", cfg.rules.overrides), "off")
        cfg, _ = load_config_from_toml('[rules]\n"LLM-03/single-char" = true\n', "/r")
        self.assertEqual(rule_level("LLM-03", "single-char", cfg.rules.overrides), "warn")

    def test_category_beats_parent(self) -> None:
        text = '[rules]\n"LLM-03" = "off"\n"LLM-03/vague-name" = "block"\n'
        cfg, err = load_config_from_toml(text, "/r")
        self.assertIsNone(err)
        self.assertEqual(rule_level("LLM-03", "vague-name", cfg.rules.overrides), "block")
        self.assertEqual(rule_level("LLM-03", "single-char", cfg.rules.overrides), "off")

    def test_invalid_level_rejected(self) -> None:
        _, err = load_config_from_toml('[rules]\n"LLM-03" = "loud"\n', "/r")
        self.assertIn(
            '[rules] value for \'LLM-03\' must be "block", "warn", "off" or a boolean.',
            err or "",
        )

    def test_config_set_level(self) -> None:
        text, err = mutate_rule_config("", action="set", key="LLM-03/vague-name", value="block")
        self.assertIsNone(err)
        self.assertIn('[rules]\n"LLM-03/vague-name" = "block"', text or "")
        cfg, cfg_err = load_config_from_toml(text, "/r")
        self.assertIsNone(cfg_err)
        self.assertEqual(rule_level("LLM-03", "vague-name", cfg.rules.overrides), "block")

    def test_false_override_resolves_to_off(self) -> None:
        self.assertEqual(rule_level("LLM-03", "single-char", {"LLM-03": False}), "off")

    def test_set_bare_rule_clears_category_overrides(self) -> None:
        start = '[rules]\n"LLM-03/vague-name" = "block"\n'
        text, err = mutate_rule_config(start, action="set", key="LLM-03", value="off")
        self.assertIsNone(err)
        self.assertNotIn("vague-name", text or "")
        cfg, cfg_err = load_config_from_toml(text, "/r")
        self.assertIsNone(cfg_err)
        self.assertEqual(rule_level("LLM-03", "vague-name", cfg.rules.overrides), "off")

    def test_set_category_leaves_sibling_entries_alone(self) -> None:
        start = '[rules]\n"LLM-03/single-char" = "off"\n'
        text, err = mutate_rule_config(start, action="set", key="LLM-03/vague-name", value="warn")
        self.assertIsNone(err)
        self.assertIn('"LLM-03/single-char" = "off"', text or "")
        cfg, cfg_err = load_config_from_toml(text, "/r")
        self.assertIsNone(cfg_err)
        self.assertEqual(rule_level("LLM-03", "single-char", cfg.rules.overrides), "off")
        self.assertEqual(rule_level("LLM-03", "vague-name", cfg.rules.overrides), "warn")

    def test_set_invalid_bare_rule_level_is_an_error(self) -> None:
        text, err = mutate_rule_config("", action="set", key="LLM-03", value="loud")
        self.assertIsNone(text)
        self.assertIn("Invalid level 'loud' for LLM-03", err or "")

    def test_complexity_mode_error_resolves_block(self) -> None:
        cfg, err = load_config_from_toml('complexity_mode = "error"\n', "/r")
        self.assertIsNone(err)
        self.assertEqual(rule_level("CANON-05", "complexity", cfg.rules.overrides), "block")
        cfg, err = load_config_from_toml('complexity_mode = "advisory"\n', "/r")
        self.assertIsNone(err)
        self.assertEqual(rule_level("CANON-05", "complexity", cfg.rules.overrides), "warn")


def _finding(
    rule: str, category: str, confidence: Literal["structural", "review-candidate"] = "structural"
) -> Violation:
    return Violation("a.py", 1, rule, "finding", category, confidence)


class ApplyLevelsTests(unittest.TestCase):
    def test_escape_bag_stays_block_and_arity_review_candidate_warns(self) -> None:
        # Task 0.29 P3: an unresolved-supertype escape-bag finding is a review-candidate and warns;
        # a structural one blocks. Task 0.14 demotes CANON-03/arity review candidates.
        escape = _finding("CANON-03", "escape-bag", "review-candidate")
        (demoted,) = apply_levels([escape], {})
        self.assertEqual(demoted.level, "warn")
        (kept,) = apply_levels([_finding("CANON-03", "escape-bag", "structural")], {})
        self.assertEqual(kept.level, "block")
        (arity,) = apply_levels([_finding("CANON-03", "arity", "review-candidate")], {})
        self.assertEqual(arity.level, "warn")
        (empty,) = apply_levels([_finding("LLM-02", "empty-catch", "review-candidate")], {})
        self.assertEqual(empty.level, "block")

    def test_demoting_row_turns_review_candidate_warn(self) -> None:
        escape = _finding("CANON-03", "escape-bag", "review-candidate")
        demoting = replace(ROWS_BY_KEY["CANON-03/escape-bag"], demote_review_candidates=True)
        with mock.patch.dict(ROWS_BY_KEY, {"CANON-03/escape-bag": demoting}):
            (demoted,) = apply_levels([escape], {})
            (kept,) = apply_levels([escape], {"CANON-03/escape-bag": "block"})
        self.assertEqual(demoted.level, "warn")
        self.assertEqual(kept.level, "block")

    def test_levels_follow_table_and_off_drops(self) -> None:
        found = [
            _finding("CANON-01", "file-lines"),
            _finding("CANON-01", "fn-lines"),
            _finding("LLM-03", "vague-name"),
        ]
        self.assertEqual(
            [entry.level for entry in apply_levels(found, {})], ["warn", "block", "warn"]
        )
        self.assertEqual(
            [entry.category for entry in apply_levels(found, {"LLM-03": "off"})],
            ["file-lines", "fn-lines"],
        )

    def test_strict_skips_unpromotable(self) -> None:
        file_lines = replace(_finding("CANON-01", "file-lines"), level="warn")
        vague = replace(_finding("LLM-03", "vague-name"), level="warn")
        frozen = replace(ROWS_BY_KEY["CANON-01/file-lines"], promotable=False)
        with mock.patch.dict(ROWS_BY_KEY, {"CANON-01/file-lines": frozen}):
            promoted = promote_strict([file_lines, vague])
        self.assertEqual([entry.level for entry in promoted], ["warn", "block"])

    def test_has_blocking_ignores_warn_only(self) -> None:
        warn = replace(_finding("LLM-03", "vague-name"), level="warn")
        block = replace(_finding("LLM-02", "empty-catch"), level="block")
        self.assertFalse(has_blocking([warn]))
        self.assertTrue(has_blocking([warn, block]))


if __name__ == "__main__":
    unittest.main()
