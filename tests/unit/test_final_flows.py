"""Wave 7 final-review flow fixes F1-F5: stop-check scope, plain mv, --changed duplicates, logs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict
from topdown.shell import stop_check
from topdown.shell.event_log import append_event, append_log_lines
from topdown.shell.harness_hooks import merge_claude_settings
from topdown.shell.stop_outcome import StopJudgement
from topdown.shell.trust import write_trust

REPO_ROOT = Path(__file__).resolve().parents[2]
ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
SIX_STATEMENTS = (
    "def {name}({arg}):\n    first = {arg} + 1\n    second = first * 2\n"
    "    third = second - 3\n    fourth = third + first\n    fifth = fourth - second\n"
    "    return fifth\n"
)
FINE = "def fine_name(value: int) -> int:\n    return value\n"
STOP_COMMAND = "topdown hook --event stop"


class _RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        (self.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
        self._git("init", "-q")

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _write(self, name: str, text: str) -> None:
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def _commit_all(self) -> None:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        if (self.root / "topdown.toml").exists():
            write_trust(self.root)  # a human approved this commit (no remote: Stop needs trust)

    def _topdown(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(
            [sys.executable, "-m", "topdown", *args],
            cwd=str(self.root),
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def _stop(self, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        body = json.dumps({"hook_event_name": "Stop", "cwd": str(cwd or self.root)})
        return self._topdown("hook", "--event", "stop", stdin=body)


class StopScopeAndMoveTests(_RepoCase):
    def test_stop_from_subdirectory_still_judges_the_whole_config_root(self) -> None:
        self._write("sub/d.py", FINE)
        self._commit_all()
        self._write("c.py", ORDER_BAD)
        result = self._stop(cwd=self.root / "sub")
        self.assertEqual(result.returncode, 2)
        self.assertIn("c.py", result.stderr)

    def test_plain_mv_of_a_flagged_file_is_not_new(self) -> None:
        self._write("a.py", ORDER_BAD)
        self._commit_all()
        (self.root / "a.py").rename(self.root / "c.py")
        self.assertEqual(self._stop().returncode, 0)
        changed = self._topdown("check", "--changed", ".")
        self.assertEqual(changed.returncode, 0, changed.stdout + changed.stderr)

    def test_unrelated_new_file_beside_a_deletion_still_blocks(self) -> None:
        self._write("a.py", FINE)
        self._commit_all()
        (self.root / "a.py").unlink()
        self._write("c.py", ORDER_BAD)
        self.assertEqual(self._stop().returncode, 2)


class ChangedDuplicateTests(_RepoCase):
    def test_changed_reports_duplicate_of_an_unchanged_file(self) -> None:
        self._write("u.py", SIX_STATEMENTS.format(name="compute_total", arg="value"))
        self._commit_all()
        self._write("w.py", SIX_STATEMENTS.format(name="sum_order", arg="value"))
        full = self._topdown("check", ".")
        changed = self._topdown("check", "--changed", ".")
        self.assertIn("duplicate-function", full.stdout)
        self.assertIn("duplicate-function", changed.stdout)
        self.assertIn("w.py", changed.stdout)

    def test_changed_keeps_unchanged_file_findings_out(self) -> None:
        self._write("u.py", ORDER_BAD)
        self._commit_all()
        self._write("w.py", FINE)
        changed = self._topdown("check", "--changed", ".")
        self.assertEqual(changed.returncode, 0, changed.stdout + changed.stderr)


class EventLogNewlineTests(unittest.TestCase):
    def test_append_after_unterminated_last_line_starts_a_new_line(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            log_dir = root / ".topdown"
            log_dir.mkdir()
            triage = log_dir / "triage.jsonl"
            triage.write_text('{"rule":"X/y","verdict":"tp"}', encoding="utf-8")
            self.assertIsNone(append_log_lines(root, "triage.jsonl", ['{"rule":"Z/w"}']))
            events = log_dir / "events.jsonl"
            events.write_text('{"event":"edit"}', encoding="utf-8")
            self.assertIsNone(append_event(root, {"event": "stop"}))
            for path in (triage, events):
                lines = path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(lines), 2)
                self.assertTrue(all(isinstance(json.loads(line), dict) for line in lines))


class StopOutputContractTests(_RepoCase):
    def test_warn_only_goes_to_stdout_system_message_not_stderr(self) -> None:
        self._write("a.py", SIX_STATEMENTS.format(name="alpha", arg="value"))
        self._commit_all()
        self._write("b.py", SIX_STATEMENTS.format(name="beta", arg="other"))
        result = self._stop()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("duplicate-function", json.loads(result.stdout)["systemMessage"])

    def test_could_not_check_is_a_system_message_without_double_period(self) -> None:
        bare = tempfile.TemporaryDirectory()
        self.addCleanup(bare.cleanup)
        (Path(bare.name) / "topdown.toml").write_text("", encoding="utf-8")
        (Path(bare.name) / "a.py").write_text(FINE, encoding="utf-8")
        result = self._stop(cwd=Path(bare.name))
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        message = json.loads(result.stdout)["systemMessage"]
        self.assertTrue(message.startswith("Topdown stop check skipped:"))
        self.assertNotIn("..", message)

    def test_blocking_stays_exit_two_on_stderr(self) -> None:
        self._write("a.py", FINE)
        self._commit_all()
        self._write("c.py", ORDER_BAD)
        result = self._stop()
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("Topdown end-of-turn check:", result.stderr)

    def test_internal_crash_exits_zero_with_system_message(self) -> None:
        with (
            mock.patch.object(stop_check, "_check", side_effect=RuntimeError("boom")),
            mock.patch("builtins.print") as printed,
        ):
            code = stop_check.run_stop_check("{}")
        self.assertEqual(code, 0)
        message = json.loads(printed.call_args.args[0])["systemMessage"]
        self.assertEqual(message, "Topdown stop check crashed: RuntimeError: boom")

    def test_trade_line_survives_three_warn_lines(self) -> None:
        self._write("a.py", FINE)
        self._commit_all()
        self._write("b.py", FINE)
        self._stop()  # records the stop state, so no base notice is added after the trade line
        warns = tuple(
            Violation("b.py", number, "LLM-03", "message", "single-char", level="warn")
            for number in (1, 2, 3)
        )
        trade = "this change cut B from 30% to 10%."
        judgement = StopJudgement(HookVerdict((), warns, ()), (), trade, 1)
        buffer = io.StringIO()
        payload = json.dumps({"cwd": str(self.root)})
        with (
            mock.patch("topdown.shell.stop_judge.judge_changed", return_value=(judgement, None)),
            contextlib.redirect_stdout(buffer),
        ):
            code = stop_check.run_stop_check(payload)
        self.assertEqual(code, 0)
        message = json.loads(buffer.getvalue())["systemMessage"]
        self.assertEqual(message.splitlines()[-1], trade)


class StopReinstallTests(unittest.TestCase):
    def test_reinstall_keeps_user_added_fields(self) -> None:
        entry = {"type": "command", "command": STOP_COMMAND, "timeout": 30}
        merged = merge_claude_settings({"hooks": {"Stop": [{"hooks": [entry]}]}}, uninstall=False)
        stop_hooks = merged["hooks"]["Stop"][0]["hooks"]  # type: ignore[index]
        self.assertEqual(stop_hooks, [entry])


if __name__ == "__main__":
    unittest.main()
