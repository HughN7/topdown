"""The always-on digest: packaging, consistency with core/base.md, the SessionStart hook, doctor."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from tests.unit._oracle import ROOT_DIR
from tests.unit._phrases import BANNED_PHRASES
from topdown.shell.doctor import check_harness_setup
from topdown.shell.doctor_setup import HOOK_COUNT, SKILL_DIFFERS, SKILL_MISSING, digest_row
from topdown.shell.harness_hooks import (
    TOPDOWN_DIGEST_COMMAND,
    merge_claude_settings,
    validate_parsed_json_shape,
)
from topdown.shell.hook import run_session_start_hook

DIGEST_TEXT = (ROOT_DIR / "core" / "digest.md").read_text(encoding="utf-8")
BASE_TEXT = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
# The SessionStart command older releases wrote; setup must upgrade it, never keep both.
LEGACY_DIGEST_COMMAND = "topdown rules --digest"
SESSION_START_COMMAND = "topdown hook --event session-start"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def session_commands(settings: dict) -> list[str]:
    entries = settings.get("hooks", {}).get("SessionStart", [])
    return [hook["command"] for entry in entries for hook in entry["hooks"]]


class TestDigestText(unittest.TestCase):
    def test_digest_stays_within_twelve_lines(self) -> None:
        self.assertLessEqual(len(DIGEST_TEXT.splitlines()), 12)

    def test_digest_numbers_match_core_base(self) -> None:
        for phrase in ("target 60 code lines, 80 is the cap", "warn at 3, block at 4"):
            self.assertIn(phrase, BASE_TEXT)
            self.assertIn(phrase, DIGEST_TEXT)
        self.assertIn("400 target, 800 cap", BASE_TEXT)
        self.assertIn("400 target, 800 cap", DIGEST_TEXT)

    def test_digest_names_the_key_habits(self) -> None:
        for needle in ("--outline", "Newspaper order", "depth claims", "topdown rules <pack>"):
            self.assertIn(needle, DIGEST_TEXT)

    def test_digest_has_no_banned_phrase(self) -> None:
        lowered = DIGEST_TEXT.lower()
        for phrase in BANNED_PHRASES:
            self.assertNotIn(phrase, lowered)

    def test_rules_digest_prints_the_packaged_file(self) -> None:
        proc = run_cli("rules", "--digest")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.rstrip("\n"), DIGEST_TEXT.rstrip("\n"))

    def test_rules_digest_rejects_extra_arguments(self) -> None:
        self.assertEqual(run_cli("rules", "--digest", "python").returncode, 2)


class TestDigestHook(unittest.TestCase):
    def test_install_is_idempotent_and_keeps_foreign_entries(self) -> None:
        foreign = {"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}
        base = {"hooks": {"SessionStart": [foreign]}}
        once = merge_claude_settings(base, uninstall=False)
        twice = merge_claude_settings(once, uninstall=False)
        self.assertEqual(once, twice)
        self.assertEqual(session_commands(twice), ["echo hi", TOPDOWN_DIGEST_COMMAND])

    def test_uninstall_removes_only_the_digest(self) -> None:
        mixed = {
            "hooks": {
                "SessionStart": [
                    {
                        "hooks": [
                            {"type": "command", "command": "echo hi"},
                            {"type": "command", "command": TOPDOWN_DIGEST_COMMAND},
                        ]
                    }
                ]
            }
        }
        removed = merge_claude_settings(mixed, uninstall=True)
        self.assertEqual(session_commands(removed), ["echo hi"])
        installed = merge_claude_settings({}, uninstall=False)
        self.assertEqual(merge_claude_settings(installed, uninstall=True), {})

    def test_opt_out_installs_no_digest_and_removes_an_earlier_one(self) -> None:
        fresh = merge_claude_settings({}, uninstall=False, digest=False)
        self.assertNotIn("SessionStart", fresh["hooks"])
        installed = merge_claude_settings({}, uninstall=False)
        dropped = merge_claude_settings(installed, uninstall=False, digest=False)
        self.assertNotIn("SessionStart", dropped["hooks"])

    def test_bad_session_start_shape_is_rejected(self) -> None:
        error = validate_parsed_json_shape("claude", Path("s.json"), {"hooks": {"SessionStart": 3}})
        self.assertIn("SessionStart", error or "")

    def test_legacy_rules_digest_entry_is_upgraded_without_a_duplicate(self) -> None:
        foreign = {"hooks": [{"type": "command", "command": "echo hi"}]}
        legacy = {"hooks": [{"type": "command", "command": LEGACY_DIGEST_COMMAND}]}
        old_settings = {"hooks": {"SessionStart": [foreign, legacy]}}
        upgraded = merge_claude_settings(old_settings, uninstall=False)
        self.assertEqual(session_commands(upgraded), ["echo hi", SESSION_START_COMMAND])
        self.assertEqual(merge_claude_settings(upgraded, uninstall=False), upgraded)

    def test_uninstall_removes_a_legacy_rules_digest_entry(self) -> None:
        legacy = {
            "hooks": {
                "SessionStart": [{"hooks": [{"type": "command", "command": LEGACY_DIGEST_COMMAND}]}]
            }
        }
        self.assertEqual(merge_claude_settings(legacy, uninstall=True), {})


class TestSetupCli(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.home = Path(tmp.name) / "home"
        self.repo.mkdir()
        self.home.mkdir()
        self.settings = self.repo / ".claude" / "settings.json"

    def setup_args(self, *extra: str) -> list[str]:
        return [
            "setup",
            str(self.repo),
            "--scope",
            "local",
            "--agent",
            "claude,cursor,antigravity",
            "--home",
            str(self.home),
            "--yes",
            *extra,
        ]

    def test_setup_installs_digest_once_and_uninstall_removes_it(self) -> None:
        self.assertEqual(run_cli(*self.setup_args()).returncode, 0)
        self.assertEqual(run_cli(*self.setup_args()).returncode, 0)
        loaded = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(session_commands(loaded), [TOPDOWN_DIGEST_COMMAND])
        for other in (".cursor/hooks.json", ".agents/hooks.json"):
            text = (self.repo / other).read_text(encoding="utf-8")
            self.assertNotIn("digest", text)
        self.assertEqual(run_cli(*self.setup_args("--uninstall")).returncode, 0)
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), {})

    def test_setup_upgrades_a_legacy_rules_digest_entry_in_place(self) -> None:
        self.settings.parent.mkdir(parents=True)
        legacy = {
            "hooks": {
                "SessionStart": [{"hooks": [{"type": "command", "command": LEGACY_DIGEST_COMMAND}]}]
            }
        }
        self.settings.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertEqual(run_cli(*self.setup_args()).returncode, 0)
        loaded = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(session_commands(loaded), [SESSION_START_COMMAND])

    def test_no_digest_flag_skips_the_session_start_hook(self) -> None:
        self.assertEqual(run_cli(*self.setup_args("--no-digest")).returncode, 0)
        loaded = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertNotIn("SessionStart", loaded["hooks"])
        self.assertIn("PostToolUse", loaded["hooks"])


class TestDoctorRows(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.repo = Path(tmp.name) / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.home.mkdir()

    def rows(self, prefix: str) -> list[tuple[str, str]]:
        checks = check_harness_setup(self.home, self.repo)
        return [(c.status, c.detail) for c in checks if c.name.startswith(prefix)]

    def install(self) -> Path:
        args = ["setup", str(self.repo), "--scope", "local", "--agent", "claude", "--yes"]
        self.assertEqual(run_cli(*args, "--home", str(self.home)).returncode, 0)
        return self.repo / ".claude" / "settings.json"

    def test_no_install_gives_only_the_digest_row(self) -> None:
        self.assertEqual(self.rows("setup"), [])
        self.assertEqual([status for status, _ in self.rows("digest")], ["ok"])

    def test_healthy_install_is_ok(self) -> None:
        self.install()
        self.assertEqual([status for status, _ in self.rows("setup hooks")], ["ok"])
        self.assertEqual([status for status, _ in self.rows("setup skills")], ["ok"])

    def test_missing_and_duplicate_entries_warn_with_the_fix(self) -> None:
        path = self.install()
        loaded = json.loads(path.read_text(encoding="utf-8"))
        del loaded["hooks"]["SessionStart"]
        loaded["hooks"]["Stop"] = loaded["hooks"]["Stop"] * 2
        path.write_text(json.dumps(loaded), encoding="utf-8")
        status, detail = self.rows("setup hooks")[0]
        self.assertEqual(status, "warn")
        self.assertIn("digest entry missing", detail)
        self.assertIn("Stop entry present 2 times", detail)
        self.assertIn("topdown setup", detail)

    def test_legacy_rules_digest_command_warns_until_setup_is_rerun(self) -> None:
        path = self.install()
        loaded = json.loads(path.read_text(encoding="utf-8"))
        loaded["hooks"]["SessionStart"][0]["hooks"][0]["command"] = LEGACY_DIGEST_COMMAND
        path.write_text(json.dumps(loaded), encoding="utf-8")
        status, detail = self.rows("setup hooks")[0]
        self.assertEqual(status, "warn")
        self.assertIn("digest entry missing", detail)
        self.assertIn("topdown setup", detail)

    def test_doctor_command_warns_about_a_doubled_stop_entry(self) -> None:
        path = self.install()
        loaded = json.loads(path.read_text(encoding="utf-8"))
        loaded["hooks"]["Stop"] = loaded["hooks"]["Stop"] * 2
        path.write_text(json.dumps(loaded), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "topdown", "doctor", "--json"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "HOME": str(self.home), "PYTHONPATH": str(ROOT_DIR)},
            check=False,
        )
        checks = json.loads(proc.stdout)["checks"]
        hooks = [check for check in checks if check["name"].startswith("setup hooks")]
        self.assertEqual([check["status"] for check in hooks], ["warn"])
        self.assertIn(HOOK_COUNT.format(label="Stop", found=2, wanted=1), hooks[0]["detail"])

    def test_edited_or_missing_skill_file_warns(self) -> None:
        self.install()
        skills = self.repo / ".claude" / "skills"
        (skills / "topdown" / "SKILL.md").write_text("stale", encoding="utf-8")
        (skills / "topdown-review" / "SKILL.md").unlink()
        status, detail = self.rows("setup skills")[0]
        self.assertEqual(status, "warn")
        self.assertIn(SKILL_DIFFERS.format(skill="topdown", path="SKILL.md"), detail)
        self.assertIn(SKILL_MISSING.format(skill="topdown-review", path="SKILL.md"), detail)

    def test_doctor_rows_have_no_banned_trust_phrase(self) -> None:
        path = self.install()
        path.write_text("{}", encoding="utf-8")
        checks = check_harness_setup(self.home, self.repo)
        text = " ".join(check.detail for check in checks).lower()
        for phrase in ("run `topdown trust`", "run topdown trust", "until approved"):
            self.assertNotIn(phrase, text)

    def test_digest_row_is_ok_for_the_packaged_file(self) -> None:
        self.assertEqual(digest_row()[1], "ok")


class TestSessionStartDigestInProcess(unittest.TestCase):
    """The SessionStart digest rule, called in-process (CLI form: tests/test_hook_cmd.py)."""

    def session_start(self, payload_cwd: Path) -> tuple[int, str]:
        payload = json.dumps({"hook_event_name": "SessionStart", "cwd": str(payload_cwd)})
        out = StringIO()
        with redirect_stdout(out):
            code = run_session_start_hook(payload)
        return code, out.getvalue().rstrip("\n")

    def test_a_payload_cwd_with_no_config_above_it_prints_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            self.assertEqual(self.session_start(Path(tmp_dir)), (0, ""))

    def test_the_payload_cwd_decides_not_the_process_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            nested = Path(tmp_dir) / "repo" / "pkg"
            nested.mkdir(parents=True)
            config = Path(tmp_dir) / "repo" / "topdown.toml"
            config.write_text("# Topdown config\n", encoding="utf-8")
            start = os.getcwd()
            os.chdir(tmp_dir)  # the process cwd has no config above it; the payload's cwd does
            try:
                result = self.session_start(nested)
            finally:
                os.chdir(start)
        self.assertEqual(result, (0, DIGEST_TEXT.rstrip("\n")))
