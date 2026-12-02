"""`topdown doctor`: one hooks row when every Topdown hook is gone (design 5, F11 part 1)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from topdown.shell.doctor import _emit, check_harness_setup, check_setup
from topdown.shell.doctor_setup import harness_setup_rows
from topdown.shell.harness_hooks import TOPDOWN_HOOK_COMMAND, TOPDOWN_STOP_COMMAND

HOOKS_ROW_NAME = "hooks"


def _settings_with(*commands: str) -> str:
    hooks = {"PostToolUse": [{"hooks": [{"type": "command", "command": TOPDOWN_HOOK_COMMAND}]}]}
    if TOPDOWN_STOP_COMMAND in commands:
        hooks["Stop"] = [{"hooks": [{"type": "command", "command": TOPDOWN_STOP_COMMAND}]}]
    return json.dumps({"hooks": hooks})


class DoctorHooksRowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.cwd = Path(self.tmp.name) / "proj"
        (self.home / ".claude").mkdir(parents=True)
        self.cwd.mkdir()

    def _hooks_rows(self) -> list[tuple[str, str, str]]:
        return [
            row for row in harness_setup_rows([self.home / ".claude"]) if row[0] == HOOKS_ROW_NAME
        ]

    def test_doctor_hooks_row_when_all_hooks_gone(self) -> None:
        (self.home / ".claude" / "settings.json").write_text('{"hooks": {}}', encoding="utf-8")
        rows = self._hooks_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "warn")
        self.assertIn("no Topdown hooks found", rows[0][2])
        self.assertIn("run `topdown setup`", rows[0][2])

    def test_doctor_hooks_row_is_written_once_for_many_folders(self) -> None:
        (self.cwd / ".claude").mkdir()
        checks = check_harness_setup(home=self.home, cwd=self.cwd)
        hooks = [check for check in checks if check.name == HOOKS_ROW_NAME]
        self.assertEqual(len(hooks), 1)
        self.assertEqual(hooks[0].status, "warn")

    def test_doctor_hooks_row_absent_when_no_claude_folder_exists(self) -> None:
        bare_home = Path(self.tmp.name) / "bare"
        bare_home.mkdir()
        checks = check_harness_setup(home=bare_home, cwd=self.cwd)
        self.assertEqual([check.name for check in checks if check.name == HOOKS_ROW_NAME], [])

    def test_doctor_hooks_row_absent_when_some_hooks_remain(self) -> None:
        (self.home / ".claude" / "settings.json").write_text(
            _settings_with(TOPDOWN_STOP_COMMAND), encoding="utf-8"
        )
        self.assertEqual(self._hooks_rows(), [])
        rows = harness_setup_rows([self.home / ".claude"])
        self.assertTrue(any(row[0].startswith("setup hooks") for row in rows))

    def test_doctor_hooks_row_warns_without_failing_the_exit_code(self) -> None:
        (self.home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
        checks = check_harness_setup(home=self.home, cwd=self.cwd)
        hooks = [check for check in checks if check.name == HOOKS_ROW_NAME]
        self.assertEqual(hooks[0].status, "warn")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(_emit(hooks, as_json=False), 0)

    def test_doctor_outside_git_repo_has_no_traceback(self) -> None:
        self.assertEqual(check_setup(self.cwd), [])


if __name__ == "__main__":
    unittest.main()
