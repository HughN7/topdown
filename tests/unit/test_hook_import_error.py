"""Tests for lazy hook imports (one-line ImportError) and doctor hook command self-checks."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import topdown
from topdown.shell.doctor import check_hook_command
from topdown.shell.harness_hooks import TOPDOWN_HOOK_COMMAND, TOPDOWN_STOP_COMMAND

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_with_blocked_module(
    module_name: str, argv: list[str], *, use_cli: bool = False
) -> subprocess.CompletedProcess[str]:
    if use_cli:
        entry = f"from topdown.shell.cli import main_entry; raise SystemExit(main_entry({argv!r}))"
    else:
        entry = (
            f"sys.argv = ['topdown', *{argv!r}]; "
            "from topdown.shell.entry import main; "
            "raise SystemExit(main())"
        )
    script = f"import sys; sys.modules[{module_name!r}] = None; {entry}"
    return subprocess.run(
        [sys.executable, "-c", script],
        env=_subprocess_env(),
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _subprocess_env(**extra: str) -> dict[str, str]:
    existing = os.environ.get("PYTHONPATH", "")
    pythonpath = f"{REPO_ROOT}{os.pathsep}{existing}" if existing else str(REPO_ROOT)
    return {**os.environ, "PYTHONPATH": pythonpath, **extra}


class HookLazyImportTests(unittest.TestCase):
    def test_cli_commands_import_succeeds_without_hook_modules(self) -> None:
        script = (
            "import sys; "
            "sys.modules['topdown.shell.hook'] = None; "
            "sys.modules['topdown.shell.stop_check'] = None; "
            "sys.modules['topdown.shell.pre_tool_guard'] = None; "
            "sys.modules['topdown.shell.antigravity'] = None; "
            "import topdown.shell.cli_commands; "
            "print('ok')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=_subprocess_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_hook_edit_import_error_prints_one_line_no_traceback(self) -> None:
        proc = _run_with_blocked_module("topdown.shell.hook", ["hook"], use_cli=True)
        self._assert_one_line_error(proc, "topdown.shell.hook")

    def test_hook_stop_import_error_prints_one_line_no_traceback(self) -> None:
        proc = _run_with_blocked_module(
            "topdown.shell.stop_check", ["hook", "--event", "stop"], use_cli=True
        )
        self._assert_one_line_error(proc, "topdown.shell.stop_check")

    def test_hook_session_start_import_error_prints_one_line_no_traceback(self) -> None:
        proc = _run_with_blocked_module(
            "topdown.shell.hook", ["hook", "--event", "session-start"], use_cli=True
        )
        self._assert_one_line_error(proc, "topdown.shell.hook")

    def test_hook_antigravity_import_error_prints_one_line_no_traceback(self) -> None:
        proc = _run_with_blocked_module(
            "topdown.shell.antigravity",
            ["hook", "--harness", "antigravity"],
            use_cli=True,
        )
        self._assert_one_line_error(proc, "topdown.shell.antigravity")

    def test_entry_pre_tool_fast_path_import_error_prints_one_line(self) -> None:
        proc = _run_with_blocked_module(
            "topdown.shell.pre_tool_guard", ["hook", "--pre-tool"], use_cli=False
        )
        self._assert_one_line_error(proc, "topdown.shell.pre_tool_guard")

    def _assert_one_line_error(
        self, proc: subprocess.CompletedProcess[str], module_name: str
    ) -> None:
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        lines = [line for line in proc.stderr.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, proc.stderr)
        self.assertIn("hook import failed", lines[0])
        self.assertIn(module_name, lines[0])


class DoctorHookCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.cwd = Path(self.tmp.name) / "proj"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        self.cwd.mkdir()

    def _install_claude_hooks(self) -> None:
        payload = {
            "hooks": {
                "PostToolUse": [{"hooks": [{"type": "command", "command": TOPDOWN_HOOK_COMMAND}]}],
                "Stop": [{"hooks": [{"type": "command", "command": TOPDOWN_STOP_COMMAND}]}],
            }
        }
        (self.claude / "settings.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_no_installed_hooks_skips_probe(self) -> None:
        with mock.patch("topdown.shell.doctor_setup.subprocess.run") as run_mock:
            checks = check_hook_command(home=self.home, cwd=self.cwd)
        self.assertEqual(checks, [])
        run_mock.assert_not_called()

    def test_missing_executable_fails_cleanly(self) -> None:
        self._install_claude_hooks()
        with mock.patch("topdown.shell.doctor_setup.shutil.which", return_value=None):
            checks = check_hook_command(home=self.home, cwd=self.cwd)
        self.assertEqual(checks[0].status, "fail")
        self.assertIn("not found on PATH", checks[0].detail)

    def test_matching_version_reports_ok(self) -> None:
        self._install_claude_hooks()
        fake = subprocess.CompletedProcess(
            ["/usr/bin/topdown", "--version"],
            0,
            stdout=f"topdown {topdown.__version__}\n",
            stderr="",
        )
        with (
            mock.patch("topdown.shell.doctor_setup.shutil.which", return_value="/usr/bin/topdown"),
            mock.patch("topdown.shell.doctor_setup.subprocess.run", return_value=fake),
        ):
            checks = check_hook_command(home=self.home, cwd=self.cwd)
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0].status, "ok")
        self.assertIn(f"topdown {topdown.__version__}", checks[0].detail)

    def test_version_mismatch_warns(self) -> None:
        self._install_claude_hooks()
        fake = subprocess.CompletedProcess(
            ["/usr/bin/topdown", "--version"],
            0,
            stdout="topdown 0.10.2\n",
            stderr="",
        )
        with (
            mock.patch("topdown.shell.doctor_setup.shutil.which", return_value="/usr/bin/topdown"),
            mock.patch("topdown.shell.doctor_setup.subprocess.run", return_value=fake),
        ):
            checks = check_hook_command(home=self.home, cwd=self.cwd)
        self.assertEqual(checks[0].status, "warn")
        self.assertIn("0.10.2", checks[0].detail)
        self.assertIn(topdown.__version__, checks[0].detail)

    def test_timeout_fails_cleanly(self) -> None:
        self._install_claude_hooks()
        with (
            mock.patch("topdown.shell.doctor_setup.shutil.which", return_value="/usr/bin/topdown"),
            mock.patch(
                "topdown.shell.doctor_setup.subprocess.run",
                side_effect=subprocess.TimeoutExpired(["topdown", "--version"], 5),
            ),
        ):
            checks = check_hook_command(home=self.home, cwd=self.cwd)
        self.assertEqual(checks[0].status, "fail")
        self.assertIn("timed out", checks[0].detail)

    def test_broken_hook_import_fails_cleanly(self) -> None:
        self._install_claude_hooks()
        fake = subprocess.CompletedProcess(
            ["/usr/bin/topdown", "--version"],
            0,
            stdout=f"topdown {topdown.__version__}\n",
            stderr="",
        )
        with (
            mock.patch("topdown.shell.doctor_setup.shutil.which", return_value="/usr/bin/topdown"),
            mock.patch("topdown.shell.doctor_setup.subprocess.run", return_value=fake),
            mock.patch(
                "topdown.shell.doctor_setup.importlib.import_module",
                side_effect=ImportError("no module named broken_dep"),
            ),
        ):
            checks = check_hook_command(home=self.home, cwd=self.cwd)
        import_checks = [check for check in checks if check.name == "hook imports"]
        self.assertEqual(len(import_checks), 1)
        self.assertEqual(import_checks[0].status, "fail")
        self.assertIn("broken_dep", import_checks[0].detail)


if __name__ == "__main__":
    unittest.main()
