"""`topdown hook --harness antigravity`: documented stdin and stdout shapes, run through the CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from topdown.core.audit.moves import SETTINGS_TAILS
from topdown.shell.harness_hooks import merge_antigravity_hooks
from topdown.shell.pre_tool_guard import SETTINGS_REASON, _reason_for
from topdown.shell.setup_cmd import SetupOptions, execute_setup

REPO = Path(__file__).resolve().parents[2]
GOOD = "def add_totals(first: int, second: int) -> int:\n    return first + second\n"
BAD = GOOD + (
    "\n\ndef pick(first: int) -> int:\n    for one in range(first):\n        if one:\n"
    "            while first:\n                if one > 2:\n"
    "                    for two in range(3):\n"
    "                        print(two)\n    return first\n"
)


class AntigravityHookTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.repo = self.make_repo("repo")

    def make_repo(self, name: str) -> Path:
        repo = self.base / name
        repo.mkdir()
        (repo / "topdown.toml").write_text("", "utf-8")
        (repo / "app.py").write_text(GOOD, "utf-8")
        identity = ["-c", "user.name=t", "-c", "user.email=t@t"]
        for args in (
            ["init", "-q", "-b", "main"],
            ["add", "-A"],
            [*identity, "commit", "-qm", "x"],
        ):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        subprocess.run(
            [sys.executable, "-m", "topdown", "trust"],
            check=True,
            capture_output=True,
            cwd=repo,
            env={**os.environ, "PYTHONPATH": str(REPO)},
        )
        return repo

    # [L1] Run one hook from an unrelated folder (Antigravity's cwd field is not the process cwd)
    def hook(self, *flags: str, code: int = 0, **fields: object) -> dict[str, object]:
        payload = {
            "cwd": str(self.repo),
            "workspacePaths": [str(self.repo)],
            "conversationId": "conv-1",
            **fields,
        }
        done = subprocess.run(
            [sys.executable, "-m", "topdown", "hook", "--harness", "antigravity", *flags],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            cwd=self.base,
            env={**os.environ, "PYTHONPATH": str(REPO)},
        )
        self.assertEqual(done.returncode, code, done.stderr)
        parsed = json.loads(done.stdout)
        assert isinstance(parsed, dict)
        return parsed

    def edit(self, path: str = "app.py", conversation: str = "conv-1") -> dict[str, object]:
        call = {"id": "1", "name": "edit_file", "args": {"Path": path}}
        return self.hook(toolCall=call, conversationId=conversation, error="")

    def before_model(self, conversation: str = "conv-1") -> dict[str, object]:
        return self.hook("--event", "pre-invocation", conversationId=conversation)

    def stop(self, **fields: object) -> dict[str, object]:
        reason = {"terminationReason": "NO_TOOL_CALL", "continuationActive": False}
        return self.hook("--event", "stop", **{**reason, **fields})

    def write_bad(self, repo: Path | None = None) -> None:
        ((repo or self.repo) / "app.py").write_text(BAD, "utf-8")

    def step_text(self, reply: dict[str, object]) -> str:
        (step,) = reply["injectSteps"]  # type: ignore[misc]
        return step["systemMessage"]["systemMessage"]

    def test_edit_findings_reach_the_model_before_its_next_call_once(self) -> None:
        self.write_bad()
        self.assertEqual(self.edit(), {})
        self.assertIn("CANON-05", self.step_text(self.before_model()))
        self.assertEqual(self.before_model(), {})

    def test_a_clean_edit_leaves_nothing_to_deliver(self) -> None:
        self.assertEqual(self.edit(), {})
        self.assertEqual(self.before_model(), {})

    def test_findings_go_only_to_the_conversation_that_made_the_edit(self) -> None:
        self.write_bad()
        self.edit(conversation="conv-1")
        self.assertEqual(self.before_model("conv-2"), {})
        self.assertIn("CANON-05", self.step_text(self.before_model("conv-1")))

    def test_two_edits_are_delivered_together(self) -> None:
        self.write_bad()
        (self.repo / "other.py").write_text(BAD, "utf-8")
        self.edit()
        self.edit(str(self.repo / "other.py"))
        text = self.step_text(self.before_model())
        self.assertIn("app.py", text)
        self.assertIn("other.py", text)

    def test_findings_that_cannot_be_stored_fail_loudly(self) -> None:
        self.write_bad()
        shutil.rmtree(self.repo / ".topdown")
        (self.repo / ".topdown").write_text("a file where the folder goes", "utf-8")
        call = {"id": "1", "name": "edit_file", "args": {"Path": "app.py"}}
        self.hook(toolCall=call, code=2)

    def test_the_edit_is_logged_under_the_conversation(self) -> None:
        self.write_bad()
        self.edit()
        self.assertIn('"conv-1"', (self.repo / ".topdown/events.jsonl").read_text("utf-8"))

    def test_stop_continues_with_the_findings(self) -> None:
        self.write_bad()
        reply = self.stop()
        self.assertEqual(reply["decision"], "continue")
        self.assertIn("CANON-05", str(reply["reason"]))

    def test_a_repeated_stop_changes_only_the_reason_text(self) -> None:
        self.write_bad()
        first, second = self.stop(), self.stop()
        self.assertEqual(set(first), set(second))
        self.assertEqual((first["decision"], second["decision"]), ("continue", "continue"))
        self.assertIn("CANON-05", str(second["reason"]))
        self.assertEqual(self.stop(continuationActive=True), {"decision": "stop"})

    def test_stop_lets_a_continuation_end(self) -> None:
        self.write_bad()
        self.assertEqual(self.stop(continuationActive=True), {"decision": "stop"})

    def test_stop_lets_a_clean_turn_end(self) -> None:
        self.assertEqual(self.stop(), {"decision": "stop"})

    def test_stop_never_overrides_a_cancel_an_error_or_a_limit(self) -> None:
        self.write_bad()
        for reason in ("USER_CANCELED", "ERROR", "MAX_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED"):
            with self.subTest(reason=reason):
                self.assertEqual(self.stop(terminationReason=reason), {"decision": "stop"})

    def test_stop_checks_every_workspace(self) -> None:
        second = self.make_repo("second")
        self.write_bad(second)
        reply = self.stop(workspacePaths=[str(self.repo), str(second)])
        self.assertEqual(reply["decision"], "continue")

    def test_stop_without_a_workspace_ends(self) -> None:
        self.assertEqual(self.stop(cwd="", workspacePaths=[]), {"decision": "stop"})

    def guard(self, name: str, **args: str) -> dict[str, object]:
        return self.hook("--pre-tool", toolCall={"id": "1", "name": name, "args": args})

    def test_guarded_calls_always_ask_the_human(self) -> None:
        for name, args in (
            ("run_command", {"CommandLine": "topdown trust"}),
            ("run_command", {"CommandLine": "git push"}),
            ("edit_file", {"Path": ".agents/hooks.json"}),
            ("write_file", {"Path": str(self.repo / ".agents/hooks.json")}),
        ):
            with self.subTest(args=args):
                reply = self.guard(name, **args)
                self.assertEqual(reply["decision"], "force_ask")
                self.assertTrue(reply["reason"])

    def test_other_calls_follow_antigravitys_own_policy(self) -> None:
        self.assertEqual(self.guard("run_command", CommandLine="ls"), {"decision": "allow"})
        self.assertEqual(self.guard("edit_file", Path="app.py"), {"decision": "allow"})

    def test_unreadable_payload_still_answers_with_the_required_decision(self) -> None:
        done = subprocess.run(
            [sys.executable, "-m", "topdown", "hook", "--harness", "antigravity", "--pre-tool"],
            input="not json",
            capture_output=True,
            text=True,
            cwd=self.base,
            env={**os.environ, "PYTHONPATH": str(REPO)},
        )
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {"decision": "allow"}))

    def test_the_digest_is_injected_only_where_topdown_governs(self) -> None:
        reply = self.hook("--event", "session-start")
        self.assertIn("topdown check --outline", self.step_text(reply))
        (self.repo / "topdown.toml").unlink()
        self.assertEqual(self.hook("--event", "session-start"), {})

    def test_an_ungoverned_repo_stays_silent(self) -> None:
        plain = self.base / "plain"
        plain.mkdir()
        subprocess.run(["git", "init", "-q", str(plain)], check=True)
        self.repo = plain
        self.write_bad()
        self.assertEqual(self.edit(), {})
        self.assertEqual(self.before_model(), {})
        self.assertFalse((self.repo / ".topdown").exists())


class AntigravitySetupTests(unittest.TestCase):
    def test_every_event_is_wired_in_the_documented_shape(self) -> None:
        merged = merge_antigravity_hooks({}, uninstall=False)
        assert merged is not None
        block = merged["topdown-guard"]
        assert isinstance(block, dict)
        self.assertEqual(
            sorted(block), ["PostToolUse", "PreInvocation", "PreToolUse", "SessionStart", "Stop"]
        )
        for event in ("PreInvocation", "SessionStart", "Stop"):
            self.assertIn("--harness antigravity", block[event][0]["command"])
        for event in ("PreToolUse", "PostToolUse"):
            self.assertIn("--harness antigravity", block[event][0]["hooks"][0]["command"])
        self.assertIn("run_command", block["PreToolUse"][0]["matcher"])

    def test_no_digest_leaves_out_session_start(self) -> None:
        merged = merge_antigravity_hooks({}, uninstall=False, digest=False)
        assert merged is not None
        self.assertNotIn("SessionStart", merged["topdown-guard"])  # type: ignore[arg-type]

    def test_setup_upgrades_the_old_block_and_keeps_other_hooks(self) -> None:
        old = {"topdown-guard": {"PostToolUse": []}, "mine": {"Stop": []}}
        merged = merge_antigravity_hooks(old, uninstall=False)
        assert merged is not None
        self.assertEqual(merged["mine"], {"Stop": []})
        self.assertIn("Stop", merged["topdown-guard"])  # type: ignore[arg-type]
        self.assertEqual(merge_antigravity_hooks(merged, uninstall=True), {"mine": {"Stop": []}})

    def test_hook_file_edits_are_guarded_and_audited(self) -> None:
        for path in ("/work/.agents/hooks.json", "/home/me/.gemini/config/hooks.json"):
            self.assertEqual(_reason_for({"tool_input": {"file_path": path}}), SETTINGS_REASON)
        self.assertIn("/.agents/hooks.json", SETTINGS_TAILS)


class AntigravityAuditRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "repo"
        self.home = Path(folder.name) / "home"
        self.repo.mkdir()
        self.home.mkdir()
        self.local = self.repo / ".agents/rules/topdown-audit.md"

    def setup_agent(self, **overrides: object) -> None:
        options = {"scope": "local", "agents": ("antigravity",), "yes": True, **overrides}
        _, error = execute_setup(
            SetupOptions(target_dir=self.repo, home_dir=self.home, **options)  # type: ignore[arg-type]
        )
        self.assertIsNone(error)

    def test_the_audit_is_a_manual_rule_the_model_never_loads(self) -> None:
        self.setup_agent()
        text = self.local.read_text("utf-8")
        front, body = text.removeprefix("---\n").split("\n---\n", 1)
        self.assertIn("trigger: manual", front.splitlines())
        self.assertNotIn("disable-model-invocation", front)
        self.assertIn("topdown audit --since <commit> --json", body)
        self.assertNotIn("$ARGUMENTS", body)
        self.assertNotIn("/topdown-audit", text)
        self.assertLess(len(text.encode()), 24_000)

    def test_it_is_never_installed_as_a_skill_the_model_can_see(self) -> None:
        self.setup_agent()
        self.assertFalse((self.repo / ".agents/skills/topdown-audit").exists())

    def test_global_scope_uses_the_global_rules_folder(self) -> None:
        self.setup_agent(scope="global")
        self.assertTrue((self.home / ".gemini/config/rules/topdown-audit.md").is_file())
        self.assertFalse(self.local.exists())

    def test_no_skills_skips_it_and_uninstall_removes_only_it(self) -> None:
        self.setup_agent(install_skills=False)
        self.assertFalse(self.local.exists())
        self.setup_agent()
        mine = self.local.with_name("mine.md")
        mine.write_text("mine", "utf-8")
        self.setup_agent(uninstall=True)
        self.assertFalse(self.local.exists())
        self.assertTrue(mine.is_file())


if __name__ == "__main__":
    unittest.main()
