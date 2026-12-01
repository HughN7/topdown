"""An internal crash of the Stop hook fails closed once, never loops, and is recorded."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.shell import doctor, stop_check, stop_crash
from topdown.shell.event_log import LOG_DIR, LOG_FILE, read_events
from topdown.shell.stop_crash import (
    INTERNAL_FAILURE,
    INTERNAL_FAILURE_ACTIVE,
    crash_error,
    last_crash,
    record_crash,
)


def _stop(root: Path, *, active: object) -> tuple[int, str, str]:
    payload: dict[str, object] = {"cwd": str(root)}
    if active is not None:
        payload["stop_hook_active"] = active
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(stop_check, "_check", side_effect=RuntimeError("boom\nsecond line")),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        code = stop_check.run_stop_check(json.dumps(payload))
    return code, out.getvalue(), err.getvalue()


class StopCrashTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                *GIT_IDENTITY,
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "x",
            ],
            check=True,
        )

    def test_first_attempt_exits_two_with_the_message_on_stderr(self) -> None:
        for active in (None, False):
            code, out, err = _stop(self.root, active=active)
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertEqual(err.strip(), INTERNAL_FAILURE.format(error="RuntimeError: boom"))
        self.assertIn("Stop and tell the human", err)
        self.assertIn("Do not retry", err)
        self.assertIn("`topdown doctor`", err)

    def test_retry_exits_zero_with_a_loud_system_message(self) -> None:
        code, out, err = _stop(self.root, active=True)
        self.assertEqual((code, err), (0, ""))
        message = json.loads(out)["systemMessage"]
        self.assertEqual(message, INTERNAL_FAILURE_ACTIVE.format(error="RuntimeError: boom"))
        self.assertIn("cannot loop", message)

    def test_each_crash_is_recorded_in_the_event_log(self) -> None:
        _stop(self.root, active=None)
        _stop(self.root, active=True)
        events, _skipped = read_events(self.root)
        crashes = [entry for entry in events if entry["event"] == "stop_crash"]
        self.assertEqual(len(crashes), 2)
        self.assertEqual(crashes[0]["error"], "RuntimeError: boom")

    def test_event_write_is_best_effort(self) -> None:
        (self.root / LOG_DIR).write_text("a file, not a folder", encoding="utf-8")
        code, _out, err = _stop(self.root, active=None)
        self.assertEqual(code, 2)
        self.assertIn("Topdown itself failed", err)
        with mock.patch.object(stop_crash, "append_event", side_effect=RuntimeError("log")):
            record_crash(self.root, "X: y")  # must not raise
        with mock.patch.object(stop_crash, "crash_log_root", side_effect=ValueError("nul")):
            record_crash(self.root, "X: y")

    def test_long_multiline_errors_are_one_short_line(self) -> None:
        text = crash_error(ValueError("a" * 500 + "\nmore"))
        self.assertLessEqual(len(text), 200)
        self.assertNotIn("\n", text)
        self.assertEqual(crash_error(KeyError()), "KeyError")

    def test_not_a_git_repository_stays_a_quiet_pass(self) -> None:
        with tempfile.TemporaryDirectory() as bare:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = stop_check.run_stop_check(json.dumps({"cwd": bare}))
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn("skipped", out.getvalue())

    def test_doctor_shows_the_last_crash_as_a_warning(self) -> None:
        self.assertEqual(doctor.check_stop_crash(self.root), [])
        record_crash(self.root, "RuntimeError: first")
        record_crash(self.root, "RuntimeError: second")
        (row,) = doctor.check_stop_crash(self.root)
        self.assertEqual((row.name, row.status), ("last Stop crash", "warn"))
        self.assertIn("RuntimeError: second", row.detail)
        self.assertNotIn("first", row.detail)
        self.assertEqual(last_crash(self.root)["error"], "RuntimeError: second")  # type: ignore[index]

    def test_doctor_row_survives_an_unreadable_log(self) -> None:
        (self.root / LOG_DIR).mkdir()
        (self.root / LOG_DIR / LOG_FILE).mkdir()
        self.assertEqual(doctor.check_stop_crash(self.root), [])


if __name__ == "__main__":
    unittest.main()
