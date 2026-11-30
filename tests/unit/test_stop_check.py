"""Stop check (`topdown hook --event stop`): end-of-turn findings new since HEAD (Task 3.10)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.core.balance_trade import trade_line
from topdown.core.report.balance import Balance
from topdown.shell.harness_hooks import merge_claude_settings, validate_parsed_json_shape
from topdown.shell.trust import write_trust

REPO_ROOT = Path(__file__).resolve().parents[2]
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
SIX_STATEMENTS = (
    "def {name}({arg}):\n    first = {arg} + 1\n    second = first * 2\n"
    "    third = second - 3\n    fourth = third + first\n    fifth = fourth - second\n"
    "    return fifth\n"
)
STOP_COMMAND = "topdown hook --event stop"
USER_STOP = {"hooks": [{"type": "command", "command": "echo mine"}]}


def _balance(b_share: float, f_share: float) -> Balance:
    return Balance(b_share, f_share, 0, 10, 4)


class StopCheckTests(unittest.TestCase):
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
        (self.root / name).write_text(text, encoding="utf-8")

    def _commit_all(self) -> None:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        if (self.root / "topdown.toml").exists():
            write_trust(self.root)  # a human approved this commit (no remote: Stop needs trust)

    def _stop(self, **payload: object) -> subprocess.CompletedProcess[str]:
        body = json.dumps({"hook_event_name": "Stop", "cwd": str(self.root), **payload})
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(
            [sys.executable, "-m", "topdown", "hook", "--event", "stop"],
            cwd=str(self.root),
            input=body,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def _regress(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
        self._write("a.py", ORDER_BAD)

    def test_stop_active_exits_zero(self) -> None:
        self._regress()
        result = self._stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_stop_blocks_once_then_re_entry_lets_the_agent_finish(self) -> None:
        self._regress()
        first = self._stop(stop_hook_active=False)
        again = self._stop(stop_hook_active=True)
        self.assertEqual(first.returncode, 2)
        self.assertEqual(again.returncode, 0)

    def test_stop_blocks_on_new_block(self) -> None:
        self._regress()
        result = self._stop()
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("Topdown end-of-turn check:"))
        self.assertIn("CANON-01", result.stderr)
        self.assertIn("a.py", result.stderr)

    def test_stop_ignores_preexisting_findings(self) -> None:
        self._write("a.py", ORDER_BAD)
        self._commit_all()
        self._write("a.py", ORDER_BAD + "\n\nLIMIT = 3\n")
        self.assertEqual(self._stop().returncode, 0)

    def test_stop_clean_tree_exits_zero(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
        self.assertEqual(self._stop().returncode, 0)

    def test_stop_warn_only_exits_zero(self) -> None:
        self._write("a.py", SIX_STATEMENTS.format(name="alpha", arg="value"))
        self._commit_all()
        self._write("b.py", SIX_STATEMENTS.format(name="beta", arg="other"))
        result = self._stop()
        self.assertEqual(result.returncode, 0)
        self.assertIn("duplicate-function", json.loads(result.stdout)["systemMessage"])
        self.assertEqual(result.stderr, "")

    def test_stop_duplicate_of_changed_file_against_unchanged_one(self) -> None:
        self._write("b.py", SIX_STATEMENTS.format(name="beta", arg="other"))
        self._commit_all()
        self._write("a.py", SIX_STATEMENTS.format(name="alpha", arg="value"))
        result = self._stop()
        self.assertEqual(result.returncode, 0)
        self.assertIn("duplicate-function", json.loads(result.stdout)["systemMessage"])

    def test_stop_parse_error_is_a_notice_never_a_block(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
        self._write("a.py", ORDER_GOOD + "\n\ndef broken(:\n")
        self._write(
            "menu.rs", "pub struct Menu {\n    pub f: Option<Box<dyn 'static + Fn(usize)>>,\n}\n"
        )
        result = self._stop()
        self.assertEqual(result.returncode, 0, result.stderr)
        message = json.loads(result.stdout)["systemMessage"]
        self.assertIn("could not fully check a.py: parse error at line", message)
        self.assertIn("may be a grammar gap", message)
        self.assertEqual(result.stderr, "")

    def test_stop_logs_event(self) -> None:
        self._regress()
        self._stop()
        lines = (self.root / ".topdown" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[-1])
        self.assertEqual((event["event"], event["outcome"]), ("stop", "blocked"))
        self.assertEqual(len(event["new_block"]), 1)

    def test_stop_without_config_is_silent(self) -> None:
        (self.root / "topdown.toml").unlink()
        self._regress()
        result = self._stop()
        self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_trade_line(self) -> None:
        line = trade_line(_balance(0.30, 0.05), _balance(0.10, 0.25))
        self.assertEqual(line, "this change cut B from 30% to 10% by raising F from 5% to 25%.")
        self.assertEqual(trade_line(_balance(0.30, 0.05), _balance(0.40, 0.25)), "")
        self.assertEqual(trade_line(_balance(0.30, 0.05), _balance(0.10, 0.08)), "")
        self.assertEqual(trade_line(_balance(0.30, 0.20), _balance(0.10, 0.15)), "")


class ClaudeStopRegistrationTests(unittest.TestCase):
    def _settings(self, content: dict[str, object]) -> Path:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = Path(temp_dir.name) / "settings.json"
        path.write_text(json.dumps(content), encoding="utf-8")
        return path

    def _merge(self, path: Path, *, uninstall: bool) -> dict[str, object]:
        current = json.loads(path.read_text(encoding="utf-8"))
        merged = merge_claude_settings(current, uninstall=uninstall)
        path.write_text(json.dumps(merged), encoding="utf-8")
        return merged

    def test_setup_installs_stop_hook_idempotent(self) -> None:
        path = self._settings({"hooks": {"Stop": [USER_STOP]}})
        first = self._merge(path, uninstall=False)
        second = self._merge(path, uninstall=False)
        self.assertEqual(first, second)
        hooks = second["hooks"]
        assert isinstance(hooks, dict)
        self.assertEqual(
            hooks["Stop"],
            [USER_STOP, {"hooks": [{"type": "command", "command": STOP_COMMAND}]}],
        )
        self.assertIn("PostToolUse", hooks)

    def test_uninstall_removes_only_topdown_stop(self) -> None:
        path = self._settings({"model": "m", "hooks": {"Stop": [USER_STOP]}})
        self._merge(path, uninstall=False)
        cleaned = self._merge(path, uninstall=True)
        self.assertEqual(cleaned, {"model": "m", "hooks": {"Stop": [USER_STOP]}})

    def test_uninstall_drops_empty_hooks(self) -> None:
        path = self._settings({})
        self._merge(path, uninstall=False)
        self.assertEqual(self._merge(path, uninstall=True), {})

    def test_validate_rejects_malformed_stop(self) -> None:
        target = Path("settings.json")
        bad_list = validate_parsed_json_shape("claude", target, {"hooks": {"Stop": {}}})
        bad_entry = validate_parsed_json_shape("claude", target, {"hooks": {"Stop": [1]}})
        bad_inner = validate_parsed_json_shape(
            "claude", target, {"hooks": {"Stop": [{"hooks": 1}]}}
        )
        self.assertIn("hooks.Stop", bad_list or "")
        self.assertIn("hooks.Stop", bad_entry or "")
        self.assertIn("'Stop' entry", bad_inner or "")
        self.assertIsNone(validate_parsed_json_shape("claude", target, {"hooks": {"Stop": []}}))


if __name__ == "__main__":
    unittest.main()
