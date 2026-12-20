"""The settings summary lists every setting with value, source and a truthful way to change it."""

from __future__ import annotations

import shlex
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
    load_config_from_toml,
    mutate_rule_config,
)
from topdown.core.config_summary import BANDS_KEY, SettingRow, build_rows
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
    return keys | {"exclude_dirs", "order", "baseline", "overrides"}


class CompletenessTests(unittest.TestCase):
    def test_every_dataclass_field_has_a_row(self) -> None:
        self.assertEqual(set(flat_settings(TopdownConfig())), _expected_keys())

    def test_every_topdown_config_field_is_accounted_for(self) -> None:
        covered = {"rules", "thresholds", "boundaries", "paths", "hook", "exclude_dirs"}
        covered |= {"overrides", "order", "baseline", "root_posix", "notices"}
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
    def test_spelled_keys_are_listed_and_the_rest_are_counted(self) -> None:
        text = "\n".join(_summary("[thresholds]\nmax_complexity = 20\n"))
        self.assertIn("max_complexity=20  change: topdown config set max_complexity 20", text)
        self.assertNotIn("require_tier_tags", text)
        total = len(flat_settings(TopdownConfig()))
        self.assertIn(f"{total - 1} settings are at their defaults", text)
        self.assertIn("`topdown config show` lists them", text)

    def test_a_spelled_value_equal_to_its_default_is_counted_not_listed(self) -> None:
        text = "\n".join(_summary("[thresholds]\nmax_complexity = 15\n"))
        self.assertNotIn("max_complexity=", text)
        total = len(flat_settings(TopdownConfig()))
        self.assertIn(f"{total} settings are at their defaults", text)

    def test_legacy_top_level_key_counts_as_file(self) -> None:
        text = "\n".join(_summary("max_complexity = 21\n"))
        self.assertIn("max_complexity=21  change: topdown config set max_complexity 21", text)

    def test_legacy_top_level_list_counts_as_file(self) -> None:
        text = "\n".join(_summary('pure_dirs = ["core"]\n'))
        self.assertIn('pure_dirs=["core"]  change: topdown config set pure_dirs core', text)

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
        defaults = {"a": 0, "b": None}
        rows = build_rows(
            values,
            defaults,
            frozenset({"a", "b"}),
            overridden=frozenset(),
            settable=frozenset({"a"}),
        )
        self.assertEqual(rows[0], SettingRow("a", "1", "file", "topdown config set a 1", False))
        self.assertEqual(rows[1].value, "each language decides")
        self.assertEqual(rows[1].how, "edit topdown.toml")

    def test_size_bands_says_default_only_when_it_equals_the_default(self) -> None:
        same = build_rows(
            {BANDS_KEY: {"x": 1}},
            {BANDS_KEY: {"x": 1}},
            frozenset(),
            overridden=frozenset(),
            settable=frozenset(),
        )
        custom = build_rows(
            {BANDS_KEY: {"x": 2}},
            {BANDS_KEY: {"x": 1}},
            frozenset(),
            overridden=frozenset(),
            settable=frozenset(),
        )
        self.assertEqual(same[0].value, "default")
        self.assertTrue(custom[0].value.startswith("custom"), custom[0].value)


class CommandTests(unittest.TestCase):
    def test_every_settable_key_prints_a_command_that_sets_its_value(self) -> None:
        flat = flat_settings(TopdownConfig())
        rows = build_rows(
            flat,
            flat,
            frozenset(flat),
            overridden=frozenset(),
            settable=frozenset(SETTING_SECTIONS),
        )
        checked = [row for row in rows if row.key in SETTING_SECTIONS]
        self.assertEqual(len(checked), len(SETTING_SECTIONS))
        for row in checked:
            with self.subTest(key=row.key):
                words = shlex.split(row.how)
                self.assertEqual(words[:3], ["topdown", "config", "set"])
                updated, error = mutate_rule_config("", action="set", key=words[3], value=words[4])
                self.assertIsNone(error)
                config, read_error = load_config_from_toml(updated or "", "/")
                self.assertIsNone(read_error)
                self.assertEqual(flat_settings(config)[row.key], flat[row.key])

    def test_summary_prints_the_real_command_for_each_key_shown(self) -> None:
        text = "\n".join(
            _summary(
                '[thresholds]\nmax_complexity = 20\n[boundaries]\npure_dirs = ["core", "shell"]\n'
            )
        )
        self.assertIn("topdown config set max_complexity 20", text)
        self.assertIn("topdown config set pure_dirs core,shell", text)
        self.assertNotIn("KEY VALUE", text)

    def test_a_long_printed_command_is_never_wrapped(self) -> None:
        dirs = [
            "topdown/core",
            "topdown/shell/very_long_name",
            "tests/unit/things",
            "docs/superpowers/specs",
            "examples/fixtures",
        ]
        toml = "[boundaries]\npure_dirs = [" + ", ".join(f'"{item}"' for item in dirs) + "]\n"
        lines = _summary(toml)
        command = "topdown config set pure_dirs " + ",".join(dirs)
        command_lines = [line for line in lines if "topdown config set" in line]
        self.assertEqual(len(command_lines), 1, lines)
        self.assertTrue(command_lines[0].strip().endswith(command), command_lines[0])

    def test_other_text_never_breaks_inside_a_word(self) -> None:
        dirs = [
            "topdown/core",
            "topdown/shell/very_long_name",
            "tests/unit/things",
            "docs/superpowers/specs",
            "examples/fixtures",
        ]
        toml = "[boundaries]\npure_dirs = [" + ", ".join(f'"{item}"' for item in dirs) + "]\n"
        words = " ".join(_summary(toml)).split()
        self.assertIn("change:", words)
        self.assertTrue(any(word.startswith("pure_dirs=") for word in words), words)


class ValueTextTests(unittest.TestCase):
    def test_a_long_tuple_prints_a_count_not_truncated_json(self) -> None:
        from topdown.core.config_summary import _value_text

        dirs = tuple(f"package_{index}/core" for index in range(6))
        self.assertEqual(_value_text("pure_dirs", dirs, ()), "[6 items]")
        self.assertEqual(_value_text("pure_dirs", list(dirs), ()), "[6 items]")


class WrapWidthTests(unittest.TestCase):
    def test_wrapped_text_never_exceeds_the_summary_width(self) -> None:
        from topdown.core.config_summary import WRAP_WIDTH, _wrapped

        lines = _wrapped("a_setting_name with_words " * 8 + "change:")
        self.assertGreater(len(lines), 1, lines)
        self.assertTrue(all(len(line) <= WRAP_WIDTH for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
