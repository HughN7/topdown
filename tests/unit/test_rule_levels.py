"""Pins block/warn/off rule levels in [rules], boolean back-compat, and config set (Task 0.2)."""

from __future__ import annotations

import unittest

from topdown.core.config import load_config_from_toml, mutate_rule_config
from topdown.core.rule_levels import rule_level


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


if __name__ == "__main__":
    unittest.main()
