"""Pins default-ON rule config, boundary defaults, and rule mutation (Task 0.1)."""

from __future__ import annotations

import unittest

from topdown.core.bands import Band
from topdown.core.config import (
    NOT_A_STRING_LIST_MESSAGE,
    is_rule_enabled,
    load_config_from_toml,
    mutate_rule_config,
)
from topdown.core.models import VALID_RULE_CATEGORIES, VALID_RULE_IDS
from topdown.core.specs import is_svelte_path, spec_for_language, spec_for_path
from topdown.core.toml_edit import INVALID_TOML_MESSAGE, SectionEdit, _value_end, rewrite_section


class DefaultConfigTests(unittest.TestCase):
    def test_absent_toml_enables_everything(self) -> None:
        cfg, err = load_config_from_toml(None, "/repo")
        self.assertIsNone(err)
        for rule in VALID_RULE_IDS:
            self.assertTrue(is_rule_enabled(rule, None, cfg), rule)
        for entry in VALID_RULE_CATEGORIES:
            rule, category = entry.split("/")
            self.assertTrue(is_rule_enabled(rule, category, cfg), entry)
        thr = cfg.thresholds
        self.assertFalse(thr.require_tier_tags)  # tags are optional unless a project asks
        self.assertEqual(thr.bands.base["file_lines"], Band(400, 800))
        self.assertEqual(thr.max_complexity, 15)
        self.assertEqual(thr.complexity_mode, "advisory")
        self.assertFalse(cfg.boundaries.exhaustive_dirs)

    def test_exhaustive_defaults_true_with_boundaries_and_opts_out(self) -> None:
        cfg, _ = load_config_from_toml('[boundaries]\npure_dirs = ["src/domain"]\n', "/repo")
        self.assertTrue(cfg.boundaries.exhaustive_dirs)
        self.assertEqual(cfg.boundaries.pure_dirs, ("src/domain",))
        text = '[boundaries]\npure_dirs = ["src/domain"]\nexhaustive_dirs = false\n'
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertFalse(cfg.boundaries.exhaustive_dirs)

    def test_legacy_top_level_keys(self) -> None:
        text = 'require_tier_tags = false\nexclude_dirs = ["dist/", "docs"]\n'
        cfg, err = load_config_from_toml(text, "/repo")
        self.assertIsNone(err)
        self.assertFalse(cfg.thresholds.require_tier_tags)
        self.assertEqual(cfg.exclude_dirs, ("dist", "docs"))

    def test_invalid_toml_and_types_report_errors(self) -> None:
        self.assertIsNotNone(load_config_from_toml("[[[", "/repo")[1])
        self.assertIsNotNone(load_config_from_toml("require_tier_tags = 3\n", "/repo")[1])
        self.assertIsNotNone(load_config_from_toml('[rules]\n"CANON-99" = false\n', "/repo")[1])


class MutateTests(unittest.TestCase):
    def test_disable_parent_clears_children(self) -> None:
        start = '[rules]\n"CANON-05/nested-ternary" = true\n'
        text, err = mutate_rule_config(start, action="disable", key="CANON-05")
        self.assertIsNone(err)
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertFalse(is_rule_enabled("CANON-05", "nested-ternary", cfg))
        self.assertFalse(is_rule_enabled("CANON-05", None, cfg))
        self.assertNotIn("nested-ternary", text)

    def test_unknown_id_errors(self) -> None:
        text, err = mutate_rule_config("", action="disable", key="CANON-99")
        self.assertIsNone(text)
        self.assertIsInstance(err, str)

    def test_enable_reset_and_set(self) -> None:
        text, _ = mutate_rule_config("", action="disable", key="LLM-03/vague-name")
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertFalse(is_rule_enabled("LLM-03", "vague-name", cfg))
        self.assertTrue(is_rule_enabled("LLM-03", "single-char", cfg))
        text, _ = mutate_rule_config(text or "", action="reset", key="LLM-03/vague-name")
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertTrue(is_rule_enabled("LLM-03", "vague-name", cfg))
        text, err = mutate_rule_config(
            text or "", action="set", key="max_function_lines", value="100"
        )
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertEqual(cfg.thresholds.max_function_lines, 100)
        text, _ = mutate_rule_config(text or "", action="set", key="exhaustive_dirs", value="false")
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertFalse(cfg.boundaries.exhaustive_dirs)
        self.assertIsNotNone(mutate_rule_config("", action="set", key="bogus", value="1")[1])
        self.assertIsNotNone(mutate_rule_config("", action="nope", key="LLM-03")[1])


class MultilineValueTests(unittest.TestCase):
    def test_set_replaces_whole_multiline_array(self) -> None:
        start = '[boundaries]\npure_dirs = [\n    "a",\n    "b",\n]\nshell_dirs = ["s"]\n'
        text, err = mutate_rule_config(start, action="set", key="pure_dirs", value="x,y")
        self.assertIsNone(err)
        cfg, cfg_err = load_config_from_toml(text, "/repo")
        self.assertIsNone(cfg_err)
        self.assertEqual(cfg.boundaries.pure_dirs, ("x", "y"))
        self.assertEqual(cfg.boundaries.shell_dirs, ("s",))

    def test_reset_removes_whole_multiline_value_and_output_is_valid(self) -> None:
        start = '[rules]\n"LLM-03/vague-name" = false\n"LLM-03/single-char" = false\n'
        text, err = mutate_rule_config(start, action="reset", key="LLM-03")
        self.assertIsNone(err)
        self.assertNotIn("LLM-03", text or "")
        nested = '[boundaries]\nextra_io_imports = [\n  "a",\n  "b"\n]\n'
        text, err = mutate_rule_config(nested, action="set", key="extra_io_imports", value="z")
        cfg, _ = load_config_from_toml(text, "/repo")
        self.assertEqual(cfg.boundaries.extra_io_imports, ("z",))

    def test_reset_in_rules_section_keeps_comments_and_other_sections(self) -> None:
        start = (
            '[rules]\n# keep me\n"LLM-03/vague-name" = false\n"LLM-03" = false\n'
            '"CANON-05" = false\n\n[thresholds]\nmax_complexity = 12\n'
        )
        text, err = mutate_rule_config(start, action="reset", key="LLM-03")
        self.assertIsNone(err)
        self.assertEqual(
            text, '[rules]\n# keep me\n"CANON-05" = false\n\n[thresholds]\nmax_complexity = 12\n'
        )

    def test_rewrite_refuses_to_write_invalid_toml(self) -> None:
        text, err = rewrite_section("[rules]\n", SectionEdit("rules", frozenset(), ("oops ===",)))
        self.assertIsNone(text)
        self.assertTrue((err or "").startswith(INVALID_TOML_MESSAGE.format(error="")), err)

    def test_value_end_falls_back_to_section_end_for_unterminated_value(self) -> None:
        lines = ["a = [", '  "x",', "b = 1"]
        self.assertEqual(_value_end(lines, 0, 3), 2)
        self.assertEqual(_value_end(["a = 1", "b = 2"], 0, 2), 0)


class ListSettingTypeTests(unittest.TestCase):
    def test_string_instead_of_list_is_an_error_naming_the_key(self) -> None:
        for key, text in (
            ("pure_dirs", '[boundaries]\npure_dirs = "src/core"\n'),
            ("shell_dirs", '[boundaries]\nshell_dirs = "src/shell"\n'),
            ("extra_io_imports", 'extra_io_imports = "requests"\n'),
            ("exclude_dirs", 'exclude_dirs = "dist"\n'),
        ):
            _, err = load_config_from_toml(text, "/repo")
            self.assertIn(NOT_A_STRING_LIST_MESSAGE.format(name=key), err or "", msg=key)

    def test_non_string_list_item_is_an_error(self) -> None:
        _, err = load_config_from_toml('[boundaries]\npure_dirs = ["a", 1]\n', "/repo")
        self.assertIn(NOT_A_STRING_LIST_MESSAGE.format(name="pure_dirs"), err or "")

    def test_rule_overrides_are_read_only(self) -> None:
        cfg, _ = load_config_from_toml('[rules]\n"LLM-03" = false\n', "/repo")
        with self.assertRaises(TypeError):
            cfg.rules.overrides["LLM-03"] = True  # type: ignore[index]
        self.assertEqual(cfg.rules.overrides, {"LLM-03": False})


class SpecTests(unittest.TestCase):
    def test_spec_lookup(self) -> None:
        spec = spec_for_path("a/b.py")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.name if spec else "", "python")
        self.assertIsNone(spec_for_path("x.unknown"))
        self.assertIsNotNone(spec_for_language("Rust"))
        self.assertTrue(is_svelte_path("App.svelte"))


if __name__ == "__main__":
    unittest.main()
