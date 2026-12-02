"""Pins per-language default rule levels: layering under user config, table note, empty today."""

from __future__ import annotations

import unittest
from types import MappingProxyType
from unittest import mock

from topdown.core.config import load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.lang_adapters import ADAPTERS, LanguageAdapter
from topdown.core.rule_levels import with_language_defaults
from topdown.core.rule_table import ROWS_BY_KEY, format_rule_line
from topdown.core.rules.registry import evaluate_parsed_file

RECURSIVE = (
    "def walk(node):\n    if node:\n        walk(node.next)\n    return node\n"
)


def _adapters_with(levels: dict[str, str]) -> dict[str, LanguageAdapter]:
    fake = LanguageAdapter(name="python", default_rule_levels=MappingProxyType(levels))
    return {**ADAPTERS, "python": fake}


def _recursion_levels(toml_text: str, adapters: dict[str, LanguageAdapter]) -> list[str]:
    cfg, err = load_config_from_toml(toml_text, "")
    assert err is None
    parsed = build_parsed_file(RECURSIVE, "walk.py", "")
    with mock.patch("topdown.core.rules.registry.adapter_for", lambda name: adapters[name]):
        found = evaluate_parsed_file(parsed, cfg)
    return [entry.level for entry in found if entry.category == "recursion"]


class LanguageDefaultLevelTests(unittest.TestCase):
    def test_every_supported_language_has_no_defaults(self) -> None:
        for name, adapter in ADAPTERS.items():
            self.assertEqual(dict(adapter.default_rule_levels), {}, name)

    def test_language_default_turns_rule_off(self) -> None:
        self.assertEqual(len(_recursion_levels("", _adapters_with({}))), 1)
        off = _recursion_levels("", _adapters_with({"CANON-05/recursion": "off"}))
        self.assertEqual(off, [])

    def test_user_config_beats_language_default(self) -> None:
        adapters = _adapters_with({"CANON-05/recursion": "off"})
        for text in (
            '[rules]\n"CANON-05/recursion" = "block"\n',
            '[rules]\n"CANON-05" = "block"\n',
        ):
            self.assertEqual(_recursion_levels(text, adapters), ["block"], text)

    def test_merge_drops_shadowed_defaults_and_keeps_user_keys(self) -> None:
        user = MappingProxyType({"CANON-05": "warn"})
        merged = with_language_defaults(
            {"CANON-05/recursion": "off", "LLM-03/single-char": "off"}, user
        )
        self.assertEqual(dict(merged), {"LLM-03/single-char": "off", "CANON-05": "warn"})
        self.assertIs(with_language_defaults({}, user), user)

    def test_table_line_notes_a_differing_language_default(self) -> None:
        row = ROWS_BY_KEY["CANON-05/recursion"]
        plain = format_rule_line(row)
        self.assertNotIn("{", plain)
        noted = format_rule_line(row, _adapters_with({"CANON-05/recursion": "off"}))
        self.assertTrue(noted.endswith("{python: off}"), noted)
        same = format_rule_line(row, _adapters_with({"CANON-05/recursion": row.default_level}))
        self.assertEqual(same, plain)


if __name__ == "__main__":
    unittest.main()
