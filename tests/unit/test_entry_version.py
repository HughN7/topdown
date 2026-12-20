"""Crash safety for `--version`, missing `tree_sitter`, and broken `topdown.toml` in doctor."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import topdown
from topdown.shell.cli import resolve_version

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_with_blocked_module(module_name: str, argv: list[str]) -> subprocess.CompletedProcess[str]:
    script = (
        "import sys; "
        f"sys.modules[{module_name!r}] = None; "
        f"sys.argv = ['topdown', *{argv!r}]; "
        "from topdown.shell.entry import main; "
        "raise SystemExit(main())"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _subprocess_env(**extra: str) -> dict[str, str]:
    existing = os.environ.get("PYTHONPATH", "")
    pythonpath = f"{REPO_ROOT}{os.pathsep}{existing}" if existing else str(REPO_ROOT)
    return {**os.environ, "PYTHONPATH": pythonpath, **extra}


class EntryVersionAndCrashSafetyTests(unittest.TestCase):
    def test_version_matches_package_version(self) -> None:
        self.assertEqual(resolve_version(), topdown.__version__)

    def test_version_succeeds_without_tree_sitter(self) -> None:
        proc = _run_with_blocked_module("tree_sitter", ["--version"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), f"topdown {topdown.__version__}")
        self.assertNotIn("Traceback", proc.stderr)

    def test_check_without_tree_sitter_prints_single_error_line(self) -> None:
        proc = _run_with_blocked_module("tree_sitter", ["check", "."])
        self.assertEqual(proc.returncode, 2)
        lines = [line for line in proc.stderr.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, proc.stderr)
        self.assertIn("tree_sitter", lines[0])
        self.assertNotIn("Traceback", proc.stderr)

    def test_doctor_without_tree_sitter_prints_single_error_line(self) -> None:
        proc = _run_with_blocked_module("tree_sitter", ["doctor"])
        self.assertEqual(proc.returncode, 2)
        lines = [line for line in proc.stderr.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, proc.stderr)
        self.assertIn("tree_sitter", lines[0])
        self.assertNotIn("Traceback", proc.stderr)

    def test_version_succeeds_with_broken_topdown_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "topdown.toml").write_text("not valid = [toml", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--version"],
                cwd=tmp,
                env=_subprocess_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), f"topdown {topdown.__version__}")
        self.assertNotIn("Traceback", proc.stderr)

    def test_doctor_reports_broken_topdown_toml_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp, "topdown.toml")
            config.write_text("not valid = [toml", encoding="utf-8")
            env = _subprocess_env(HOME=tmp)
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "doctor", "--config", str(config)],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("[FAIL] config:", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("Traceback", proc.stdout)


if __name__ == "__main__":
    unittest.main()
