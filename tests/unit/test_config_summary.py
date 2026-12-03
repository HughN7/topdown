"""The settings summary lists every setting with value, source and a truthful way to change it."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import fields
from pathlib import Path

from topdown.core.config import (
    SETTING_SECTIONS,
    BoundaryConfig,
    PathsConfig,
    ThresholdConfig,
    TopdownConfig,
    mutate_rule_config,
)
from topdown.core.config_summary import BANDS_KEY, SET_HOW, SettingRow, build_rows
from topdown.core.hook_config import HookConfig
from topdown.core.rule_table import ROWS_BY_KEY
from topdown.shell.config_summary import flat_settings, settings_summary


def _summary(text: str) -> list[str]:
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "topdown.toml"
        path.write_text(text, encoding="utf-8")
        return settings_summary(path)


def _expected_keys() -> set[str]:
    keys = {item.name for item in fields(ThresholdConfig)} - {"bands"} | {BANDS_KEY}
    keys |= {item.name for item in fields(BoundaryConfig)}
    keys |= {item.name for item in fields(PathsConfig)}
    keys |= {f"hook.{item.name}" for item in fields(HookConfig)}
    return keys | {"exclude_dirs", "order", "overrides"}


class CompletenessTests(unittest.TestCase):
    def test_every_dataclass_field_has_a_row(self) -> None:
        self.assertEqual(set(flat_settings(TopdownConfig())), _expected_keys())

    def test_every_topdown_config_field_is_accounted_for(self) -> None:
        covered = {"rules", "thresholds", "boundaries", "paths", "hook", "exclude_dirs"}
        covered |= {"overrides", "order", "root_posix", "notices"}
        self.assertEqual({item.name for item in fields(TopdownConfig)}, covered)

    def test_how_to_change_is_true(self) -> None:
        samples = {"bool": "true", "int": "7", "str": "off", "list": "a,b"}
        for key in flat_settings(TopdownConfig()):
            updated, _error = mutate_rule_config("", action="set", key=key, value="x")
            works = key in SETTING_SECTIONS
            if works:
                value = "off" if key == "complexity_mode" else samples["list"]
                kind = type(flat_settings(TopdownConfig())[key])
                value = (
                    samples["bool"] if kind is bool else samples["int"] if kind is int else value
                )
                updated, error = mutate_rule_config("", action="set", key=key, value=value)
                self.assertIsNotNone(updated, f"{key}: {error}")
            else:
                self.assertIsNone(updated, f"{key} is not settable but was offered as such")


class SourceTests(unittest.TestCase):
    def test_spelled_keys_are_file_and_rest_default(self) -> None:
        lines = "\n".join(_summary("[thresholds]\nmax_complexity = 20\n"))
        file_part, _, default_part = lines.partition("defaults (change: `topdown config set")
        self.assertIn("max_complexity=20", file_part)
        self.assertNotIn("max_complexity", default_part)
        self.assertIn("require_tier_tags=false", default_part)

    def test_legacy_top_level_key_counts_as_file(self) -> None:
        lines = "\n".join(_summary("max_complexity = 21\n"))
        self.assertLess(lines.index("max_complexity=21"), lines.index("defaults ("))

    def test_override_marks_the_key_and_notes_entries(self) -> None:
        text = '[[overrides]]\npaths = ["gen/**"]\n[overrides.thresholds]\nmax_complexity = 40\n'
        lines = "\n".join(_summary(text))
        self.assertIn("max_complexity=15*", lines)
        self.assertIn("overrides: 1 entries for gen/**", lines)

    def test_rules_note_lists_only_non_default(self) -> None:
        self.assertIn("all at their default levels", "\n".join(_summary("")))
        lines = "\n".join(_summary('[rules]\n"CANON-01" = "off"\n'))
        covered = [key for key in ROWS_BY_KEY if key.startswith("CANON-01/")]
        self.assertIn(f"{len(covered)} differ from default: CANON-01=off", lines)

    def test_unreadable_or_absent_config_gives_nothing(self) -> None:
        self.assertEqual(settings_summary(None), [])
        self.assertEqual(_summary("= = bad"), [])

    def test_control_characters_never_reach_the_output(self) -> None:
        lines = "\n".join(_summary('exclude_dirs = ["a\\u001b[31mb"]\n'))
        self.assertNotIn("\x1b", lines)

    def test_compact(self) -> None:
        self.assertLessEqual(len(_summary("")), 15)


class RowTests(unittest.TestCase):
    def test_settable_row_and_unset_value(self) -> None:
        values = {"a": 1, "b": None}
        rows = build_rows(
            values, values, frozenset({"a"}), overridden=frozenset(), settable=frozenset({"a"})
        )
        self.assertEqual(rows[0], SettingRow("a", "1", "file", SET_HOW, False))
        self.assertEqual(rows[1].value, "adapter default")


if __name__ == "__main__":
    unittest.main()
