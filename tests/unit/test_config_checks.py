"""Config warnings: unknown keys in every table, missing folders, unusable files (item 11)."""

from __future__ import annotations

import tempfile
import tomllib
import unittest
from dataclasses import fields
from pathlib import Path

from topdown.core.bands import BAND_NAMES
from topdown.core.config import (
    THRESHOLD_TYPES,
    BoundaryConfig,
    PathsConfig,
    ThresholdConfig,
    load_config_from_toml,
)
from topdown.core.config_checks import show, unknown_key_lines
from topdown.core.config_keys import LANGUAGE_NAMES, allowed_keys
from topdown.core.hook_config import HookConfig
from topdown.shell.config_check import config_check_lines


def _lines(text: str) -> tuple[str, ...]:
    return unknown_key_lines(tomllib.loads(text))


class UnknownKeyTests(unittest.TestCase):
    def test_every_parsed_key_is_known(self) -> None:
        allowed = allowed_keys()
        for kind, table in (
            (ThresholdConfig, "thresholds"),
            (BoundaryConfig, "boundaries"),
            (PathsConfig, "paths"),
            (HookConfig, "hook"),
        ):
            names = {item.name for item in fields(kind)} - {"bands"}
            self.assertLessEqual(names, allowed[table], f"{kind.__name__} key unknown in [{table}]")
        self.assertLessEqual(set(THRESHOLD_TYPES), allowed["thresholds"])
        self.assertLessEqual(set(BAND_NAMES), allowed["thresholds"])

    def test_clean_config_has_no_lines(self) -> None:
        text = (
            "[thresholds]\nmax_complexity = 20\nfunction_lines = { target = 50, max = 70 }\n"
            "[thresholds.python]\nfunction_lines = { target = 40, max = 60 }\n"
            '[boundaries]\npure_dirs = ["a"]\n[[boundaries.forbid]]\nfrom = "a"\nto = "b"\n'
            '[paths]\ntest_globs = ["t/*"]\n[hook]\nlog = false\n[workspace]\ninherit = true\n'
            '[[overrides]]\npaths = ["x"]\n[overrides.thresholds]\nmax_complexity = 30\n'
        )
        self.assertEqual(_lines('exclude_dirs = ["z"]\norder = "callers-first"\n' + text), ())
        self.assertEqual(
            _lines('extend_pure_dirs = ["q"]\n[boundaries]\nextend_layers = ["q"]'), ()
        )

    def test_each_table_reports_its_unknown_key(self) -> None:
        first = (
            "bogus = 1\n[thresholds]\nmax_complexty = 3\n[thresholds.python]\nnope = 1\n"
            "[boundaries]\npure_dir = []\n[paths]\ntest_glob = []\n"
        )
        second = (
            '[hook]\nlogg = true\n[workspace]\ninhert = true\n[[overrides]]\npaths = ["x"]\n'
            "rule = 1\n[overrides.thresholds]\nmax_complexty = 1\n"
        )
        lines = (*_lines(first), *_lines(second))
        for fragment in (
            "top level: unknown key bogus",
            "[thresholds]: unknown key max_complexty (did you mean max_complexity?)",
            "[thresholds.python]: unknown key nope",
            "[boundaries]: unknown key pure_dir (did you mean pure_dirs?)",
            "[paths]: unknown key test_glob (did you mean test_globs?)",
            "[hook]: unknown key logg (did you mean log?)",
            "[workspace]: unknown key inhert (did you mean inherit?)",
            "[[overrides]] entry 1: unknown key rule",
            "[[overrides]] entry 1 thresholds: unknown key max_complexty",
        ):
            self.assertTrue(any(fragment in line for line in lines), fragment)

    def test_wild_names_get_no_suggestion(self) -> None:
        self.assertNotIn("did you mean", _lines("zzzzzz = 1")[0])

    def test_unknown_language_table_is_reported(self) -> None:
        self.assertIn(
            "pyhton", _lines("[thresholds.pyhton]\nfile_lines = { target = 1, max = 2 }")[0]
        )
        self.assertIn("python", LANGUAGE_NAMES)

    def test_control_characters_are_escaped_and_capped(self) -> None:
        line = _lines('"bad\\u001b[31mkey" = 1')[0]
        self.assertNotIn("\x1b", line)
        self.assertIn("\\x1b", line)
        self.assertLessEqual(len(show("x" * 500)), 48)

    def test_many_unknown_keys_are_capped(self) -> None:
        lines = _lines("\n".join(f"zz{index}q = 1" for index in range(40)))
        self.assertEqual(len(lines), 7)
        self.assertIn("34 more", lines[-1])


class FileCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def check(self, text: str | bytes) -> tuple[str, ...]:
        path = self.root / "topdown.toml"
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return config_check_lines(path)

    def test_missing_pure_folder_and_existing_ones(self) -> None:
        (self.root / "core").mkdir()
        lines = self.check('[boundaries]\npure_dirs = ["core", "nope"]\nshell_dirs = ["nope2"]\n')
        self.assertEqual(len(lines), 2)
        self.assertIn("boundaries.pure_dirs lists nope", lines[0])
        self.assertIn("boundaries.shell_dirs lists nope2", lines[1])

    def test_layers_exclude_exact_file_and_globs(self) -> None:
        (self.root / "src").mkdir()
        (self.root / "src" / "one.py").write_text("x = 1\n")
        (self.root / "a b").mkdir()
        text = (
            'exclude_dirs = ["gone", "src/one.py", "a b", "src/*.py", "zz*", "**"]\n'
            '[boundaries]\nlayers = ["src", "lost"]\n'
        )
        lines = self.check(text)
        joined = "\n".join(lines)
        self.assertIn("exclude_dirs lists gone", joined)
        self.assertIn("exclude_dirs lists zz*", joined)
        self.assertIn("boundaries.layers lists lost", joined)
        self.assertEqual(len(lines), 3)

    def test_case_mismatch_is_named(self) -> None:
        (self.root / "Src").mkdir()
        lines = self.check('exclude_dirs = ["src"]\n')
        self.assertEqual(len(lines), 1)
        self.assertIn("spelled Src", lines[0])

    def test_windows_separators_resolve_like_posix(self) -> None:
        (self.root / "a" / "b").mkdir(parents=True)
        self.assertEqual(self.check('exclude_dirs = ["a\\\\b"]\n'), ())

    def test_glob_character_folder_names(self) -> None:
        (self.root / "we[ir]d").mkdir()
        self.assertEqual(self.check('exclude_dirs = ["we[ir]d"]\n'), ())

    def test_invalid_and_unreadable_files(self) -> None:
        self.assertIn("cannot be used", self.check("this is = = not toml")[0])
        self.assertIn("cannot be used", self.check(b"\xff\xfe\x00bad")[0])
        self.assertIn("cannot be used", self.check('[thresholds]\nmax_complexity = "x"\n')[-1])

    def test_huge_file_is_skipped(self) -> None:
        lines = self.check("# " + "x" * 1_100_000 + "\n")
        self.assertIn("over", lines[0])

    def test_no_file_is_silent_and_nested_files_are_not_walked(self) -> None:
        self.assertEqual(config_check_lines(None), ())
        (self.root / "pkg").mkdir()
        (self.root / "pkg" / "topdown.toml").write_text("bogus = 1\n")
        self.assertEqual(self.check("exclude_dirs = []\n"), ())

    def test_symlink_loop_does_not_hang(self) -> None:
        (self.root / "loop").symlink_to(self.root / "loop")
        self.assertEqual(len(self.check('exclude_dirs = ["loop/x"]\n')), 1)

    def test_parse_stays_valid_for_clean_config(self) -> None:
        _config, error = load_config_from_toml('exclude_dirs = ["a"]\n', self.root.as_posix())
        self.assertIsNone(error)


if __name__ == "__main__":
    unittest.main()
