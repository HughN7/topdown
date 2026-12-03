"""The end-of-run config report: wired into init, setup, doctor and config show (item 11)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BAD_KEY = "[thresholds]\nmax_complexty = 3\n"
GOOD = "[thresholds]\nrequire_tier_tags = false\n"


def _run(*args: str, cwd: Path, home: Path) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT_DIR),
        "HOME": str(home),
        "TOPDOWN_HOME": str(home),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CEILING_DIRECTORIES": str(cwd.parent),
    }
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


class OnboardCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "repo"
        self.home = base / "home"
        self.root.mkdir()
        self.home.mkdir()
        (self.root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")

    def run_topdown(self, *args: str) -> subprocess.CompletedProcess[str]:
        return _run(*args, cwd=self.root, home=self.home)

    def write_config(self, text: str) -> None:
        (self.root / "topdown.toml").write_text(text, encoding="utf-8")


class InitReportTests(OnboardCase):
    def test_text_run_ends_with_settings_and_approval(self) -> None:
        result = self.run_topdown("init", "--yes", "--no-skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Settings (value; where it comes from", result.stdout)
        self.assertIn("Approval:", result.stdout)
        self.assertNotIn("Settings (", result.stderr)

    def test_json_keeps_stdout_pure_and_moves_report_to_stderr(self) -> None:
        result = self.run_topdown("init", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        json.loads(result.stdout)  # the whole of stdout is still one JSON document
        self.assertNotIn("Settings (", result.stdout)
        self.assertIn("Settings (", result.stderr)

    def test_json_stdout_is_identical_with_and_without_a_report(self) -> None:
        first = self.run_topdown("init", "--json", "--dry-run")
        self.write_config(GOOD)
        second = self.run_topdown("init", "--json", "--dry-run")
        self.assertEqual(json.loads(first.stdout)["root"], json.loads(second.stdout)["root"])
        self.assertNotIn("Config checks", second.stdout)

    def test_broken_config_is_reported_as_unreadable_not_kept(self) -> None:
        self.write_config("= = broken")
        result = self.run_topdown("init", "--yes", "--no-skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("exists (kept", result.stdout)
        self.assertIn("cannot be read", result.stdout)

    def test_unknown_key_is_a_warning_only(self) -> None:
        self.write_config(BAD_KEY)
        result = self.run_topdown("init", "--yes", "--no-skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("max_complexty (did you mean max_complexity?)", result.stdout)


class SetupDoctorTests(OnboardCase):
    def test_setup_dry_run_prints_summary_and_json_goes_to_stderr(self) -> None:
        self.write_config(GOOD + "bogus = 1\n")
        text = self.run_topdown("setup", "--dry-run")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("Settings (value;", text.stdout)
        self.assertIn("unknown key bogus", text.stdout)
        as_json = self.run_topdown("setup", "--dry-run", "--json")
        json.loads(as_json.stdout)
        self.assertNotIn("Settings (", as_json.stdout)
        self.assertIn("Settings (", as_json.stderr)

    def test_doctor_shows_warnings_without_changing_exit_code_or_json(self) -> None:
        self.write_config(GOOD)
        clean = self.run_topdown("doctor", "--json")
        self.write_config(GOOD + "bogus = 1\n")
        warned = self.run_topdown("doctor", "--json")
        self.assertEqual(clean.returncode, warned.returncode)
        self.assertEqual(json.loads(clean.stdout).keys(), json.loads(warned.stdout).keys())
        text = self.run_topdown("doctor")
        self.assertIn("unknown key bogus", text.stdout)
        self.assertNotIn("unknown key", warned.stdout)

    def test_config_show_text_shows_check_lines_and_json_is_unchanged(self) -> None:
        self.write_config(GOOD + "bogus = 1\n")
        text = self.run_topdown("config", "show")
        self.assertIn("unknown key bogus", text.stdout)
        as_json = self.run_topdown("config", "show", "--json")
        self.assertNotIn("bogus", as_json.stdout)
        json.loads(as_json.stdout)


if __name__ == "__main__":
    unittest.main()
