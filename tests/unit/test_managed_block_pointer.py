"""Tests for hook-aware 2-line pointer mode in managed AGENTS.md/CLAUDE.md blocks."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from topdown.shell.harness_hooks import (
    LEGACY_DIGEST_COMMAND,
    TOPDOWN_ANTIGRAVITY_COMMAND,
    TOPDOWN_DIGEST_COMMAND,
)
from topdown.shell.managed_docs import (
    END_MARKER,
    START_MARKER,
    build_agents_managed_block,
    build_agents_pointer_block,
    remove_managed_agents_block,
    upsert_managed_agents_block,
)
from topdown.shell.setup_support import has_session_start_hook

ROOT_DIR = Path(__file__).resolve().parents[2]
RANGE_TOKEN = re.compile(r"\bL[1-3]\b|\[L[1-3]\]")


def _run_cli(*args: str, cwd: Path = ROOT_DIR) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _claude_session_settings(command: str = TOPDOWN_DIGEST_COMMAND) -> str:
    return json.dumps(
        {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": command}]}]}}
    )


def _antigravity_session_hooks(command: str | None = None) -> str:
    cmd = command or f"{TOPDOWN_ANTIGRAVITY_COMMAND} --event session-start"
    return json.dumps({"topdown-guard": {"SessionStart": [{"type": "command", "command": cmd}]}})


def _full_block() -> str:
    return build_agents_managed_block(
        languages=("python",),
        packs=("core/base.md", "languages/python.md"),
        verify_commands=("pytest -q",),
    )


class TestPointerBlockFormat(unittest.TestCase):
    def test_pointer_block_is_two_lines_inside_shared_markers(self) -> None:
        pointer = build_agents_pointer_block()
        lines = pointer.splitlines()
        self.assertEqual(lines[0], START_MARKER)
        self.assertEqual(lines[-1], END_MARKER)
        self.assertEqual(len(lines), 4)
        self.assertIn("SessionStart digest", pointer)
        self.assertIn("topdown rules", pointer)
        self.assertIn("topdown check --changed .", pointer)
        self.assertIn("Topdown", pointer)
        self.assertIsNone(RANGE_TOKEN.search(pointer))
        for phrase in ("topdown-ignore(", "disable the rule", "config disable", "waive"):
            self.assertNotIn(phrase, pointer)

    def test_pointer_block_replaces_full_block_idempotently_and_removes_cleanly(self) -> None:
        full = _full_block()
        pointer = build_agents_pointer_block()
        with tempfile.TemporaryDirectory() as tmp_dir:
            agents_path = Path(tmp_dir) / "AGENTS.md"
            original = f"# Guide\n\nKeep me.\n\n{full}\n\n## Footer\n\nTail.\n"
            agents_path.write_text(original, encoding="utf-8")

            self.assertEqual(
                upsert_managed_agents_block(agents_path, pointer, dry_run=True), "would_update"
            )
            self.assertEqual(agents_path.read_text(encoding="utf-8"), original)

            self.assertEqual(upsert_managed_agents_block(agents_path, pointer), "updated")
            expected = f"# Guide\n\nKeep me.\n\n{pointer}\n\n## Footer\n\nTail.\n"
            self.assertEqual(agents_path.read_text(encoding="utf-8"), expected)
            self.assertEqual(upsert_managed_agents_block(agents_path, pointer), "unchanged")

            self.assertEqual(remove_managed_agents_block(agents_path), "removed")
            self.assertEqual(
                agents_path.read_text(encoding="utf-8"),
                "# Guide\n\nKeep me.\n\n## Footer\n\nTail.\n",
            )


class TestHasSessionStartHook(unittest.TestCase):
    def test_detects_claude_and_antigravity_local_and_global_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            self.assertFalse(has_session_start_hook(repo_dir, home_dir))

            local_claude = repo_dir / ".claude" / "settings.json"
            local_claude.parent.mkdir(parents=True)
            local_claude.write_text(_claude_session_settings(LEGACY_DIGEST_COMMAND), "utf-8")
            self.assertFalse(has_session_start_hook(repo_dir, home_dir))

            local_claude.write_text("{malformed", encoding="utf-8")
            self.assertFalse(has_session_start_hook(repo_dir, home_dir))

            local_claude.write_text(_claude_session_settings(), encoding="utf-8")
            self.assertTrue(has_session_start_hook(repo_dir, home_dir))
            local_claude.unlink()

            local_override = repo_dir / ".claude" / "settings.local.json"
            local_override.write_text(_claude_session_settings(), encoding="utf-8")
            self.assertTrue(has_session_start_hook(repo_dir, home_dir))
            local_override.unlink()

            global_claude = home_dir / ".claude" / "settings.json"
            global_claude.parent.mkdir(parents=True)
            global_claude.write_text(_claude_session_settings(), encoding="utf-8")
            self.assertTrue(has_session_start_hook(repo_dir, home_dir))
            self.assertFalse(has_session_start_hook(repo_dir, home_dir, include_home=False))
            global_claude.unlink()

            local_ag = repo_dir / ".agents" / "hooks.json"
            local_ag.parent.mkdir(parents=True)
            local_ag.write_text(_antigravity_session_hooks("wrong cmd"), encoding="utf-8")
            self.assertFalse(has_session_start_hook(repo_dir, home_dir))
            local_ag.write_text(_antigravity_session_hooks(), encoding="utf-8")
            self.assertTrue(has_session_start_hook(repo_dir, home_dir))
            local_ag.unlink()

            global_ag = home_dir / ".gemini" / "config" / "hooks.json"
            global_ag.parent.mkdir(parents=True)
            global_ag.write_text(_antigravity_session_hooks(), encoding="utf-8")
            self.assertTrue(has_session_start_hook(repo_dir, home_dir))
            self.assertFalse(has_session_start_hook(repo_dir, home_dir, include_home=False))


class TestInitAndSetupPointerMode(unittest.TestCase):
    def test_init_write_agents_switches_between_full_and_pointer_block(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (repo_dir / "app.py").write_text("def run() -> int:\n    return 1\n", "utf-8")

            no_hook_proc = _run_cli(
                "init", str(repo_dir), "--write-agents", "--home", str(home_dir)
            )
            self.assertEqual(no_hook_proc.returncode, 0, msg=no_hook_proc.stderr)
            full_text = (repo_dir / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("Topdown Architecture Rules", full_text)
            self.assertIn("- **CLI:**", full_text)

            ag_hooks = repo_dir / ".agents" / "hooks.json"
            ag_hooks.parent.mkdir(parents=True)
            ag_hooks.write_text(_antigravity_session_hooks(), encoding="utf-8")

            with_hook_proc = _run_cli(
                "init", str(repo_dir), "--write-agents", "--home", str(home_dir)
            )
            self.assertEqual(with_hook_proc.returncode, 0, msg=with_hook_proc.stderr)
            self.assertEqual(
                (repo_dir / "AGENTS.md").read_text(encoding="utf-8"),
                build_agents_pointer_block() + "\n",
            )

    def test_setup_dry_run_and_non_digest_flags_preserve_full_block(self) -> None:
        full = _full_block()
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            agents_path = repo_dir / "AGENTS.md"
            original = f"# Repo\n\n{full}\n"
            agents_path.write_text(original, encoding="utf-8")

            dry_proc = _run_cli(
                "setup",
                str(repo_dir),
                "--scope",
                "local",
                "--agent",
                "claude",
                "--home",
                str(home_dir),
                "--dry-run",
                "--json",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr)
            dry_manifest = json.loads(dry_proc.stdout)
            self.assertEqual(dry_manifest["schema_version"], 1)
            doc_rows = [row for row in dry_manifest["actions"] if row["kind"] == "managed_doc"]
            self.assertEqual(len(doc_rows), 1)
            self.assertEqual(doc_rows[0]["status"], "would_update")
            self.assertEqual(agents_path.read_text(encoding="utf-8"), original)

            for extra_args in (
                ["--agent", "claude", "--no-digest"],
                ["--agent", "claude", "--no-hooks"],
                ["--agent", "cursor"],
            ):
                skip_proc = _run_cli(
                    "setup",
                    str(repo_dir),
                    "--scope",
                    "local",
                    "--home",
                    str(home_dir),
                    "--yes",
                    *extra_args,
                )
                self.assertEqual(skip_proc.returncode, 0, msg=skip_proc.stderr)
                self.assertEqual(agents_path.read_text(encoding="utf-8"), original)

    def test_setup_shrinks_existing_managed_block_and_uninstall_removes_it(self) -> None:
        full = _full_block()
        pointer = build_agents_pointer_block()
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            agents_path = repo_dir / "AGENTS.md"
            agents_path.write_text(f"# Repo\n\n{full}\n", encoding="utf-8")

            apply_proc = _run_cli(
                "setup",
                str(repo_dir),
                "--scope",
                "local",
                "--agent",
                "claude",
                "--home",
                str(home_dir),
                "--yes",
                "--json",
            )
            self.assertEqual(apply_proc.returncode, 0, msg=apply_proc.stderr)
            apply_manifest = json.loads(apply_proc.stdout)
            self.assertEqual(apply_manifest["schema_version"], 1)
            apply_doc_rows = [
                row for row in apply_manifest["actions"] if row["kind"] == "managed_doc"
            ]
            self.assertEqual(apply_doc_rows[0]["status"], "updated")
            self.assertEqual(agents_path.read_text(encoding="utf-8"), f"# Repo\n\n{pointer}\n")

            repeat_proc = _run_cli(
                "setup",
                str(repo_dir),
                "--scope",
                "local",
                "--agent",
                "claude",
                "--home",
                str(home_dir),
                "--yes",
                "--json",
            )
            self.assertEqual(repeat_proc.returncode, 0, msg=repeat_proc.stderr)
            repeat_rows = [
                row
                for row in json.loads(repeat_proc.stdout)["actions"]
                if row["kind"] == "managed_doc"
            ]
            self.assertEqual(repeat_rows[0]["status"], "unchanged")

            uninstall_proc = _run_cli(
                "uninstall",
                str(repo_dir),
                "--home",
                str(home_dir),
                "--yes",
                "--json",
            )
            self.assertEqual(uninstall_proc.returncode, 0, msg=uninstall_proc.stderr)
            self.assertEqual(json.loads(uninstall_proc.stdout)["schema_version"], 1)
            self.assertEqual(agents_path.read_text(encoding="utf-8"), "# Repo\n")

    def test_setup_skips_plain_doc_and_aborts_on_corrupted_marker(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            agents_path = repo_dir / "AGENTS.md"
            agents_path.write_text("# Plain Doc\n\nNo markers.\n", encoding="utf-8")

            plain_proc = _run_cli(
                "setup",
                str(repo_dir),
                "--scope",
                "local",
                "--agent",
                "claude",
                "--home",
                str(home_dir),
                "--yes",
                "--json",
            )
            self.assertEqual(plain_proc.returncode, 0, msg=plain_proc.stderr)
            plain_rows = [
                row
                for row in json.loads(plain_proc.stdout)["actions"]
                if row["kind"] == "managed_doc"
            ]
            self.assertEqual(plain_rows, [])
            self.assertEqual(
                agents_path.read_text(encoding="utf-8"), "# Plain Doc\n\nNo markers.\n"
            )

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (repo_dir / "AGENTS.md").write_text(f"{START_MARKER}\norphan\n", encoding="utf-8")
            bad_proc = _run_cli(
                "setup",
                str(repo_dir),
                "--scope",
                "local",
                "--agent",
                "antigravity",
                "--home",
                str(home_dir),
                "--yes",
            )
            self.assertEqual(bad_proc.returncode, 2)
            self.assertIn("AGENTS.md", bad_proc.stderr)
            self.assertFalse((repo_dir / ".agents").exists())


if __name__ == "__main__":
    unittest.main()
