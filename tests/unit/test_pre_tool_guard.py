"""PreToolUse guard: Claude Code asks the human before an agent's shell command or settings edit
approves or removes Topdown's state."""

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
from topdown.shell.harness_hooks import (
    PRE_TOOL_EDIT_MATCHER,
    merge_claude_settings,
    validate_parsed_json_shape,
)
from topdown.shell.pre_tool_guard import (
    APPROVE_TAIL,
    GUARDED_ACTIONS,
    PUSH_REASON,
    SETTINGS_REASON,
    _segment_words,
    guarded_action,
    run_pre_tool,
)

SHOULD_ASK: dict[str, tuple[str, ...]] = {
    "trust": (
        "topdown trust",
        "uvx topdown trust",
        "python -m topdown trust",
        "git add . && topdown trust && echo done",
        'bash -c "topdown trust"',
        "topdown.exe trust .",
        ".venv/Scripts/topdown trust",
        "~/.local/bin/topdown trust",
        r"C:\Users\a\.local\bin\topdown.exe trust",
        "uvx topdown@0.8.0 trust",
        r"& 'C:\tools\topdown.exe' trust",
    ),
    "hook": (
        "topdown hook --event stop",
        'echo \'{"session_id":"x"}\' | topdown hook --event stop',
        "uvx topdown hook --event edit",
        "python -m topdown hook",
        "topdown.exe hook --event stop",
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
        "git -C repo update-ref -d refs/topdown/trust",
    ),
    "push": (
        "git push",
        "git push origin main",
        "git push --force",
        "git -C repo push",
        "git -c user.name=x push origin main",
        "git --git-dir=.git push",
        "git add . && git commit -m x && git push",
        "gh repo create app --private --source=. --remote=origin --push",
        "gh repo create --push",
        "gh pr merge 12 --squash",
        "gh pr merge",
        "gh repo sync",
        "gh repo sync owner/fork --branch main",
    ),
    "remote-ref": (
        "git update-ref refs/remotes/origin/main HEAD",
        "git update-ref -d refs/remotes/origin/main",
    ),
    "uninstall": (
        "topdown uninstall --remove-config --yes",
        "topdown setup --uninstall --yes",
        "uvx topdown uninstall",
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
    "git update-ref refs/heads/x HEAD",
    "echo topdown",
    "git fetch",
    "git fetch origin",
    "git pull",
    "git pull --rebase",
    "git log --oneline push.txt",
    "git stash push -m wip",
    'git commit -m "add push notifications"',
    "git log --grep push",
    "gh pr view 12",
    "gh pr list",
    "gh repo create app --private",
    "gh repo view",
    'git commit -m "remote add x"',
    "git clean -fdx",
    "git config remote.origin.url x",
    "git config user.name x",
    "git fetch origin main",
    "topdown setup",
    "topdown --help",
    "grep hook topdown.toml",
    "",
)


class TestGuardedAction(unittest.TestCase):
    def test_the_guarded_table_matches_its_examples(self) -> None:
        self.assertEqual(set(GUARDED_ACTIONS), set(SHOULD_ASK))
        for name, commands in SHOULD_ASK.items():
            for command in commands:
                with self.subTest(command=command):
                    self.assertEqual(guarded_action(_segment_words(command)), name)
        for command in SHOULD_NOT_ASK:
            with self.subTest(command=command):
                self.assertIsNone(guarded_action(_segment_words(command)))


def _run(payload: object) -> tuple[int, str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    out = io.StringIO()
    with redirect_stdout(out):
        code = run_pre_tool(raw)
    return code, out.getvalue()


class _Repos(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.governed = base / "gov"
        (self.governed / ".git").mkdir(parents=True)
        (self.governed / "topdown.toml").write_text("", encoding="utf-8")
        (self.governed / "sub").mkdir()
        self.plain = base / "plain"
        (self.plain / ".git").mkdir(parents=True)
        self.outside = base / "outside"
        self.outside.mkdir()

    def bash(self, command: str, cwd: Path, tool: str = "Bash") -> tuple[int, str]:
        return _run({"tool_name": tool, "cwd": str(cwd), "tool_input": {"command": command}})


class TestRunPreTool(_Repos):
    def test_asks_with_a_plain_reason(self) -> None:
        for tool in ("Bash", "PowerShell"):
            code, out = self.bash("topdown trust", self.governed, tool)
            self.assertEqual(code, 0)
            decision = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(decision["hookEventName"], "PreToolUse")
            self.assertEqual(decision["permissionDecision"], "ask")
            self.assertIn(APPROVE_TAIL, decision["permissionDecisionReason"])
        _code, out = self.bash("git push", self.governed)
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(reason, PUSH_REASON)

    def test_a_governed_repo_asks_and_an_ungoverned_one_stays_quiet(self) -> None:
        self.assertEqual(self.bash("topdown check .", self.governed), (0, ""))
        self.assertIn("ask", self.bash("git push", self.governed / "sub")[1])
        self.assertEqual(self.bash(f"cd {self.plain} && git push", self.governed), (0, ""))
        for cwd in (self.plain, self.outside):
            self.assertEqual(self.bash("git push", cwd), (0, ""))
            self.assertEqual(self.bash("topdown trust", cwd), (0, ""))
        self.assertIn("ask", self.bash("topdown setup --uninstall", self.outside)[1])
        self.assertIn("ask", self.bash(f"cd {self.governed} && git push", self.outside)[1])
        self.assertIn("ask", self.bash(f"git -C {self.governed} push", self.outside)[1])
        (self.plain / ".topdown").mkdir()
        self.assertIn("ask", self.bash("git push", self.plain)[1])

    def test_fails_open_on_bad_payloads(self) -> None:
        for raw in ("", "not json", "[]", '{"tool_input": 3}', '{"tool_input": {"command": 4}}'):
            with self.subTest(raw=raw):
                self.assertEqual(_run(raw), (0, ""))

    def test_cli_flag(self) -> None:
        payload = json.dumps(
            {"cwd": str(self.governed), "tool_input": {"command": "git remote add o x"}}
        )
        for args in (["-m", "topdown"], ["-c", "from topdown.shell.entry import main; main()"]):
            done = subprocess.run(
                [sys.executable, *args, "hook", "--pre-tool"],
                input=payload,
                env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn('"ask"', done.stdout)

    def test_fast_path_does_not_import_the_cli(self) -> None:
        code = (
            "import sys, io; sys.argv=['topdown','hook','--pre-tool']; "
            "sys.stdin=io.TextIOWrapper(io.BytesIO(b'{}')); "
            "from topdown.shell.entry import main; main(); "
            "sys.exit(1 if 'typer' in sys.modules else 0)"
        )
        done = subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
            capture_output=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)


class TestSettingsEdits(_Repos):
    def edit(self, path: str, tool: str = "Edit") -> tuple[int, str]:
        return _run(
            {"tool_name": tool, "cwd": str(self.outside), "tool_input": {"file_path": path}}
        )

    def test_settings_files_ask_anywhere(self) -> None:
        for path in (
            "/p/.claude/settings.json",
            "C:\\Users\\a\\.claude\\settings.local.json",
            ".claude/settings.json",
        ):
            for tool in ("Edit", "Write", "MultiEdit"):
                with self.subTest(path=path, tool=tool):
                    out = self.edit(path, tool)[1]
                    reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
                    self.assertIn(SETTINGS_REASON, reason)

    def test_notebook_path_and_other_files_are_checked(self) -> None:
        notebook = {"cwd": ".", "tool_input": {"notebook_path": "/p/.claude/settings.json"}}
        self.assertIn("ask", _run(notebook)[1])
        self.assertEqual(self.edit("/p/src/a.py"), (0, ""))
        self.assertEqual(self.edit("/p/.claude/settings.json.bak.txt"), (0, ""))
        self.assertEqual(self.edit("/p/other/settings.json"), (0, ""))


class TestInstall(unittest.TestCase):
    def test_install_adds_shell_and_edit_entries_idempotently(self) -> None:
        once = merge_claude_settings({}, uninstall=False)
        twice = merge_claude_settings(once, uninstall=False)
        guard = {"type": "command", "command": "topdown hook --pre-tool"}
        entries = [
            {"matcher": "Bash|PowerShell", "hooks": [guard]},
            {"matcher": "Edit|Write|MultiEdit|NotebookEdit", "hooks": [guard]},
        ]
        self.assertEqual(twice["hooks"]["PreToolUse"], entries)  # type: ignore[index]
        other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint-bash"}]}
        merged = merge_claude_settings({"hooks": {"PreToolUse": [other]}}, uninstall=False)
        self.assertEqual(merged["hooks"]["PreToolUse"][0], other)  # type: ignore[index]
        self.assertEqual(len(merged["hooks"]["PreToolUse"]), 3)  # type: ignore[index]
        old = {"matcher": "Bash", "hooks": [{"type": "command", "command": guard["command"]}]}
        upgraded = merge_claude_settings({"hooks": {"PreToolUse": [old]}}, uninstall=False)
        matchers = [entry["matcher"] for entry in upgraded["hooks"]["PreToolUse"]]  # type: ignore[index]
        self.assertEqual(matchers, ["Bash|PowerShell", PRE_TOOL_EDIT_MATCHER])

    def test_uninstall_removes_only_topdown(self) -> None:
        other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint-bash"}]}
        merged = merge_claude_settings({"hooks": {"PreToolUse": [other]}}, uninstall=False)
        cleaned = merge_claude_settings(merged, uninstall=True)
        self.assertEqual(cleaned, {"hooks": {"PreToolUse": [other]}})
        installed = merge_claude_settings({}, uninstall=False)
        self.assertEqual(merge_claude_settings(installed, uninstall=True), {})

    def test_bad_pre_tool_use_shape_is_rejected(self) -> None:
        error = validate_parsed_json_shape("claude", Path("s.json"), {"hooks": {"PreToolUse": 3}})
        self.assertIn("PreToolUse", error or "")


class TestDoctor(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.repo = Path(tmp.name) / "repo"
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / "sub").mkdir()
        self.home.mkdir()

    def write(self, where: Path, name: str, payload: object) -> None:
        target = where / ".claude" / name
        target.parent.mkdir(exist_ok=True)
        target.write_text(payload if isinstance(payload, str) else json.dumps(payload))

    def status(self) -> str:
        return check_pre_tool_hook(self.home, self.repo / "sub").status

    def test_status_follows_where_the_hook_is_installed(self) -> None:
        self.assertEqual(self.status(), "ok")
        self.write(self.home, "settings.json", {"model": "x"})
        self.assertEqual(self.status(), "warn")
        self.write(self.home, "settings.json", "{broken")
        self.assertEqual(self.status(), "warn")
        installed = merge_claude_settings({}, uninstall=False)
        self.write(self.repo, "settings.json", {})
        self.write(self.home, "settings.json", installed)
        self.assertEqual(self.status(), "ok")
        self.write(self.home, "settings.json", {})
        self.assertEqual(self.status(), "warn")
        self.write(self.repo, "settings.json", installed)
        self.assertEqual(self.status(), "ok")
        self.write(self.repo, "settings.json", {})
        self.write(self.repo, "settings.local.json", installed)
        self.assertEqual(self.status(), "ok")

    def test_matcher_must_cover_both_shell_tools(self) -> None:
        guard = {"type": "command", "command": "topdown hook --pre-tool"}
        old = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [guard]}]}}
        self.write(self.repo, "settings.json", old)
        check = check_pre_tool_hook(self.home, self.repo)
        self.assertEqual(check.status, "warn")
        self.assertIn("PowerShell", check.detail)


if __name__ == "__main__":
    unittest.main()
