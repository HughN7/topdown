"""The settings summary's rules line is true to the rule table; init survives a non-UTF-8 config."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from topdown.core.rule_table import ROWS_BY_KEY, default_level
from topdown.shell.config_summary import settings_summary
from topdown.shell.init_cmd import InitOptions, run_init


def _rules_line(toml_text: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "topdown.toml"
        path.write_text(toml_text, encoding="utf-8")
        return next(line for line in settings_summary(path) if line.strip().startswith("rules:"))


def _counts() -> dict[str, int]:
    counts = {"block": 0, "warn": 0, "off": 0}
    for key in ROWS_BY_KEY:
        counts[default_level(key)] += 1
    return counts


class RulesLineTests(unittest.TestCase):
    def test_default_line_counts_the_rule_table_by_level(self) -> None:
        counts = _counts()
        line = _rules_line("")
        self.assertIn(f"{len(ROWS_BY_KEY)} checks", line)
        self.assertIn(f"{counts['block']} block", line)
        self.assertIn(f"{counts['warn']} warn", line)
        self.assertIn("all at their default levels", line)
        self.assertNotIn("13", line)

    def test_a_rule_turned_off_moves_the_counts_and_is_named(self) -> None:
        line = _rules_line('[rules]\n"CANON-01/order" = false\n')
        counts = _counts()
        was = default_level("CANON-01/order")
        self.assertIn(f"{counts[was] - 1} {was}", line)
        self.assertIn(f"{counts['off'] + 1} off", line)
        self.assertIn("CANON-01/order=off", line)
        self.assertNotIn("all at their default levels", line)

    def test_a_whole_rule_switched_off_counts_every_row_it_covers(self) -> None:
        covered = [key for key in ROWS_BY_KEY if key.startswith("LLM-01/")]
        counts = _counts()
        line = _rules_line('[rules]\n"LLM-01" = false\n')
        self.assertIn(f"{counts['off'] + len(covered)} off", line)
        self.assertIn(f"{len(covered)} differ", line)

    def test_a_level_equal_to_the_default_is_not_a_difference(self) -> None:
        was = default_level("CANON-01/order")
        line = _rules_line(f'[rules]\n"CANON-01/order" = "{was}"\n')
        self.assertIn("all at their default levels", line)


class NonUtf8ConfigTests(unittest.TestCase):
    def test_init_yes_reports_an_unreadable_config_instead_of_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_bytes(b"\xff\xfe = 1\n")
            options = InitOptions(target_dir=root, yes=True, dry_run=True, home_dir=root / "home")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_init(options)
            self.assertEqual(code, 0)
            self.assertNotIn("UnicodeDecodeError", out.getvalue() + err.getvalue())
            self.assertIn("topdown.toml cannot be used", out.getvalue())
            self.assertEqual((root / "topdown.toml").read_bytes(), b"\xff\xfe = 1\n")


if __name__ == "__main__":
    unittest.main()
