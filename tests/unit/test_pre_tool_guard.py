"""PreToolUse guard: Claude Code asks the human before an agent's shell command approves or
removes Topdown's state."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tests.unit._oracle import ROOT_DIR
from topdown.shell.doctor import check_pre_tool_hook
from topdown.shell.harness_hooks import merge_claude_settings, validate_parsed_json_shape
from topdown.shell.pre_tool_guard import GUARDED_ACTIONS, guarded_action, run_pre_tool

SHOULD_ASK: dict[str, tuple[str, ...]] = {
    "trust": (
        "topdown trust",
        "uvx topdown trust",
        "python -m topdown trust",
        "git add . && topdown trust && echo done",
        'bash -c "topdown trust"',
        "topdown.exe trust .",
    ),
    "init-force": (
        "topdown init --force",
        "topdown init --yes --force",
        "uvx topdown init --force .",
    ),
    "remove-state": (
        "rm -rf .topdown",
        "rm topdown.toml",
        "mv topdown.toml /tmp/x",
        "del topdown.toml",
        r"Remove-Item -Recurse .\.topdown",
        'sh -c "cd x && rm sub/topdown.toml"',
    ),
    "update-ref": (
        "git update-ref -d refs/topdown/trust",
        "git update-ref refs/topdown/trust HEAD",
    ),
    "push": (
        "git push",
        "git push origin main",
        "git push --force",
        "git -C repo push",
        "git add . && git commit -m x && git push",
    ),
    "remote-ref": (
        "git update-ref refs/remotes/origin/main HEAD",
        "git update-ref -d refs/remotes/origin/main",
    ),
    "remote-change": (
        "git remote add origin x",
        "git remote remove origin",
        "git remote rm origin",
        "git remote rename origin up",
        "git remote set-url origin y",
    ),
}
SHOULD_NOT_ASK = (
    "topdown check .",
    "topdown init",
    "topdown init --dry-run",
    "cat topdown.toml",
    "grep trust src/a.py",
    "ls .topdown",
    "rm build/output.txt",
    "git remote -v",
    "git remote show origin",
    "git fetch",
    "git fetch origin",
    "git pull",
    "git pull --rebase",
    "git log --oneline push.txt",
    "git update-ref refs/heads/x HEAD",
    "echo topdown",
    "",
)


class TestGuardedAction(unittest.TestCase):
    def test_every_entry_has_examples_and_vice_versa(self) -> None:
        self.assertEqual(set(GUARDED_ACTIONS), set(SHOULD_ASK))

    def test_each_entry_asks(self) -> None:
        for name, commands in SHOULD_ASK.items():
            for command in commands:
                with self.subTest(command=command):
                    self.assertEqual(guarded_action(command), name)

    def test_negatives_do_not_ask(self) -> None:
        for command in SHOULD_NOT_ASK:
            with self.subTest(command=command):
                self.assertIsNone(guarded_action(command))


def _run(payload: object) -> tuple[int, str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    out = io.StringIO()
    with redirect_stdout(out):
        code = run_pre_tool(raw)
    return code, out.getvalue()


class TestRunPreTool(unittest.TestCase):
    def test_asks_with_plain_reason(self) -> None:
        code, out = _run({"tool_name": "Bash", "tool_input": {"command": "topdown trust"}})
        self.assertEqual(code, 0)
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "ask")
        self.assertIn("only approve if you reviewed it", decision["permissionDecisionReason"])

    def test_push_reason(self) -> None:
        _code, out = _run({"tool_input": {"command": "git push"}})
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(
            reason,
            "Pushing makes this code the reviewed base Topdown compares against; "
            "only approve if you reviewed it.",
        )

    def test_quiet_for_other_commands(self) -> None:
        self.assertEqual(_run({"tool_input": {"command": "topdown check ."}}), (0, ""))

    def test_fails_open_on_bad_payloads(self) -> None:
        for raw in ("", "not json", "[]", '{"tool_input": 3}', '{"tool_input": {"command": 4}}'):
            with self.subTest(raw=raw):
                self.assertEqual(_run(raw), (0, ""))

    def test_cli_flag(self) -> None:
        payload = json.dumps({"tool_input": {"command": "git remote add o x"}})
        done = subprocess.run(
            [sys.executable, "-m", "topdown", "hook", "--pre-tool"],
            input=payload,
            env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(done.returncode, 0)
        self.assertIn('"ask"', done.stdout)


class TestInstall(unittest.TestCase):
    def test_install_adds_bash_pre_tool_use_idempotently(self) -> None:
        once = merge_claude_settings({}, uninstall=False)
        twice = merge_claude_settings(once, uninstall=False)
        self.assertEqual(
            twice["hooks"]["PreToolUse"],  # type: ignore[index]
            [
                {
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "topdown hook --pre-tool"}],
                }
            ],
        )

    def test_install_keeps_other_pre_tool_hooks(self) -> None:
        other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint-bash"}]}
        merged = merge_claude_settings({"hooks": {"PreToolUse": [other]}}, uninstall=False)
        self.assertEqual(merged["hooks"]["PreToolUse"][0], other)  # type: ignore[index]
        self.assertEqual(len(merged["hooks"]["PreToolUse"]), 2)  # type: ignore[index]

    def test_uninstall_removes_only_topdown(self) -> None:
        other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint-bash"}]}
        merged = merge_claude_settings({"hooks": {"PreToolUse": [other]}}, uninstall=False)
        cleaned = merge_claude_settings(merged, uninstall=True)
        self.assertEqual(cleaned, {"hooks": {"PreToolUse": [other]}})
        self.assertEqual(
            merge_claude_settings(merge_claude_settings({}, uninstall=False), uninstall=True), {}
        )

    def test_bad_pre_tool_use_shape_is_rejected(self) -> None:
        error = validate_parsed_json_shape("claude", Path("s.json"), {"hooks": {"PreToolUse": 3}})
        self.assertIn("PreToolUse", error or "")


class TestDoctor(unittest.TestCase):
    def test_reports_missing_and_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(check_pre_tool_hook(home, home).status, "warn")
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir()
            settings.write_text(json.dumps(merge_claude_settings({}, uninstall=False)))
            self.assertEqual(check_pre_tool_hook(home, home).status, "ok")
            settings.write_text("{broken")
            self.assertEqual(check_pre_tool_hook(home, home).status, "warn")


if __name__ == "__main__":
    unittest.main()
