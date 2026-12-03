"""Second killers for the setup, settings, order-report and tier-notice mutants (wave 12 lane B)."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config_settings import SETTINGS_BY_KEY, parse_value
from topdown.shell.setup_cmd import changed_config_lines, run_setup
from topdown.shell.setup_config import config_edits_error
from topdown.shell.setup_support import SetupOptions
from topdown.shell.tier_tag_notice import tier_tag_default_notice

CRLF_TOML = b"[thresholds]\r\nmax_complexity = 15\r\n"
DOTTED_TOML = b"thresholds.max_complexity = 15\n"
ORDER_EDIT = (("order", "callees-first"),)


class SettingIntTests(unittest.TestCase):
    def test_zero_and_non_ascii_digits_are_refused_for_an_int_setting(self) -> None:
        setting = SETTINGS_BY_KEY["max_function_lines"]
        for text in ("0", "٣"):  # "0" and the Arabic-Indic digit three
            with self.subTest(text=text):
                value, error = parse_value(setting, text)
                self.assertIsNone(value)
                self.assertIn("Invalid value", error or "")
        self.assertEqual(parse_value(setting, "7"), (7, None))


class OrderReportPathTests(unittest.TestCase):
    def test_same_caller_name_and_line_in_two_files_render_apart_on_the_cli(self) -> None:
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.ts").write_text(
                "function helperA() { return 1; }\n"
                "function helperB() { return 2; }\n"
                "function run() { return helperA() + helperB(); }\n",
                encoding="utf-8",
            )
            (root / "b.ts").write_text(
                "function helperA() { return 1; }\n"
                "function helperC() { return 3; }\n"
                "function run() { return helperA(); }\n",
                encoding="utf-8",
            )
            done = subprocess.run(
                [sys.executable, "-m", "topdown", "check", "."],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
        out = done.stdout + done.stderr
        self.assertIn("a.ts:3", out)
        self.assertIn("b.ts:3", out)
        self.assertNotIn("calls 3 helpers", out)


class TierNoticeTests(GitRepoCase):
    def test_a_key_commented_out_on_disk_keeps_the_approved_claim_silent(self) -> None:
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = true\n")
        self.commit_all()
        self.write(
            "topdown.toml", "[thresholds]\n# require_tier_tags = true\nmax_complexity = 15\n"
        )
        self.assertEqual(tier_tag_default_notice(self.root), "")


class SetupStopsFirstTests(unittest.TestCase):
    def test_dotted_key_config_stops_setup_before_any_harness_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / "repo"
            root.mkdir()
            toml = root / "topdown.toml"
            toml.write_bytes(DOTTED_TOML)
            options = SetupOptions(
                target_dir=root,
                home_dir=base / "home",
                scope="local",
                agents=("claude",),
                config_edits=ORDER_EDIT,
            )
            err = io.StringIO()
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                code = run_setup(options)
            self.assertNotEqual(code, 0)
            self.assertIn("cannot be edited", err.getvalue())
            self.assertEqual(toml.read_bytes(), DOTTED_TOML)
            self.assertFalse((root / ".claude").exists())


class ChangedLineTests(unittest.TestCase):
    def test_an_unchanged_config_row_prints_no_changed_topdown_toml_line(self) -> None:
        options = SetupOptions(
            target_dir=Path("/unused"), home_dir=Path("/unused"), config_edits=ORDER_EDIT
        )
        unchanged = {"actions": [{"kind": "config", "status": "unchanged"}]}
        updated = {"actions": [{"kind": "config", "status": "updated"}]}
        self.assertEqual(changed_config_lines(unchanged, options), [])
        self.assertEqual(len(changed_config_lines(updated, options)), 1)


class CrlfEditRefusalTests(unittest.TestCase):
    def test_config_edits_refuse_a_crlf_file_and_leave_its_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            toml = Path(tmp) / "topdown.toml"
            toml.write_bytes(CRLF_TOML)
            error = config_edits_error(toml, ORDER_EDIT)
            self.assertIn("Windows (CRLF) line endings", error or "")
            self.assertEqual(toml.read_bytes(), CRLF_TOML)


if __name__ == "__main__":
    unittest.main()
