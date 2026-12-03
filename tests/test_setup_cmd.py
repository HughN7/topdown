import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


def run_setup_cli(args: list[str]) -> int:
    from topdown.shell.cli import main_entry

    return main_entry(["setup", *args])


def run_uninstall_cli(args: list[str]) -> int:
    from topdown.shell.cli import main_entry

    return main_entry(["uninstall", *args])


class TestSetupCmd(unittest.TestCase):
    def test_setup_local_and_global_across_all_harnesses_with_temp_home(self) -> None:
        from topdown.shell.setup_cmd import resolve_home_dir

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            with mock.patch.dict(
                os.environ, {"TOPDOWN_HOME": str(home_dir / "env_home")}, clear=False
            ):
                self.assertEqual(resolve_home_dir(None), (home_dir / "env_home").resolve())
                self.assertEqual(resolve_home_dir(home_dir), home_dir.resolve())

            local_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--scope",
                    "local",
                    "--agent",
                    "all",
                    "--home",
                    str(home_dir),
                    "--yes",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(local_proc.returncode, 0, msg=local_proc.stderr + local_proc.stdout)
            local_payload = json.loads(local_proc.stdout)
            self.assertEqual(local_payload["scope"], "local")
            self.assertEqual(
                local_payload["agents"],
                ["antigravity", "claude", "cursor", "generic", "opencode"],
            )
            self.assertFalse(local_payload["dry_run"])
            self.assertFalse(local_payload["uninstall"])

            ag_local = json.loads((repo_dir / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(
                ag_local["topdown-guard"]["PostToolUse"][0]["hooks"],
                [
                    {
                        "type": "command",
                        "command": "topdown hook --harness antigravity",
                        "timeout": 15,
                    }
                ],
            )
            claude_local = json.loads(
                (repo_dir / ".claude" / "settings.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                claude_local["hooks"]["PostToolUse"][0],
                {
                    "matcher": "Edit|Write|MultiEdit",
                    "hooks": [{"type": "command", "command": "topdown hook"}],
                },
            )
            cursor_local = json.loads(
                (repo_dir / ".cursor" / "hooks.json").read_text(encoding="utf-8")
            )
            self.assertEqual(cursor_local["version"], 1)
            self.assertEqual(cursor_local["hooks"]["afterFileEdit"], [{"command": "topdown hook"}])
            mdc_text = (repo_dir / ".cursor" / "rules" / "topdown.mdc").read_text(encoding="utf-8")
            self.assertIn("alwaysApply: true", mdc_text)

            for skills_root in (
                repo_dir / ".agents" / "skills",
                repo_dir / ".claude" / "skills",
                repo_dir / ".cursor" / "skills",
            ):
                self.assertTrue((skills_root / "topdown" / "SKILL.md").is_file())
                self.assertTrue(
                    (skills_root / "topdown" / "references" / "core" / "base.md").is_file()
                )
                self.assertTrue((skills_root / "topdown-review" / "SKILL.md").is_file())
                self.assertTrue((skills_root / "topdown-refactor" / "SKILL.md").is_file())

            skill_actions = [
                entry for entry in local_payload["actions"] if entry["kind"] == "skill"
            ]
            skill_paths = [entry["path"] for entry in skill_actions]
            self.assertEqual(len(skill_paths), len(set(skill_paths)))
            self.assertEqual(list(home_dir.iterdir()), [])

            env_with_home = dict(os.environ, TOPDOWN_HOME=str(home_dir))
            global_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--scope",
                    "global",
                    "--agent=antigravity,claude,cursor,generic",
                    "--yes",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                env=env_with_home,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(global_proc.returncode, 0, msg=global_proc.stderr + global_proc.stdout)
            global_payload = json.loads(global_proc.stdout)
            self.assertEqual(global_payload["scope"], "global")

            self.assertTrue((home_dir / ".gemini" / "config" / "hooks.json").is_file())
            self.assertTrue(
                (home_dir / ".gemini" / "config" / "skills" / "topdown" / "SKILL.md").is_file()
            )
            self.assertTrue(
                (
                    home_dir / ".gemini" / "config" / "skills" / "topdown-refactor" / "SKILL.md"
                ).is_file()
            )
            self.assertTrue((home_dir / ".claude" / "settings.json").is_file())
            self.assertTrue(
                (home_dir / ".claude" / "skills" / "topdown-review" / "SKILL.md").is_file()
            )
            self.assertTrue(
                (home_dir / ".claude" / "skills" / "topdown-refactor" / "SKILL.md").is_file()
            )
            self.assertTrue((home_dir / ".cursor" / "hooks.json").is_file())
            self.assertTrue((home_dir / ".cursor" / "skills" / "topdown" / "SKILL.md").is_file())
            self.assertTrue(
                (home_dir / ".cursor" / "skills" / "topdown-refactor" / "SKILL.md").is_file()
            )
            self.assertFalse((home_dir / ".cursor" / "rules" / "topdown.mdc").exists())
            self.assertTrue((home_dir / ".agents" / "skills" / "topdown" / "SKILL.md").is_file())
            self.assertTrue(
                (home_dir / ".agents" / "skills" / "topdown-refactor" / "SKILL.md").is_file()
            )

    def test_setup_preserves_unrelated_json_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            (repo_dir / ".agents").mkdir(parents=True)
            (repo_dir / ".agents" / "hooks.json").write_text(
                json.dumps({"user-lint": {"PostToolUse": [{"matcher": "edit_file", "hooks": []}]}}),
                encoding="utf-8",
            )
            (repo_dir / ".claude").mkdir(parents=True)
            (repo_dir / ".claude" / "settings.json").write_text(
                json.dumps(
                    {
                        "permissions": {"allow": ["Read"]},
                        "env": {"FOO": "bar"},
                        "model": "claude-sonnet",
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "matcher": "Bash",
                                    "hooks": [{"type": "command", "command": "echo pre"}],
                                }
                            ],
                            "PostToolUse": [
                                {
                                    "matcher": "Bash",
                                    "hooks": [{"type": "command", "command": "echo custom"}],
                                },
                                {
                                    "matcher": "Edit|Write|MultiEdit",
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "python3 enforcement/run_hook.py",
                                        }
                                    ],
                                },
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            (repo_dir / ".cursor").mkdir(parents=True)
            (repo_dir / ".cursor" / "hooks.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "customFlag": True,
                        "hooks": {"afterFileEdit": [{"command": "prettier --write"}]},
                    }
                ),
                encoding="utf-8",
            )

            for run_idx in range(2):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "topdown",
                        "setup",
                        str(repo_dir),
                        "--agent",
                        "antigravity",
                        "--agent",
                        "claude",
                        "--agent",
                        "cursor",
                        "--home",
                        str(home_dir),
                        "--yes",
                        "--json",
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(
                    proc.returncode, 0, msg=f"run={run_idx}: {proc.stderr + proc.stdout}"
                )
                if run_idx == 1:
                    payload = json.loads(proc.stdout)
                    hook_statuses = {
                        entry["status"] for entry in payload["actions"] if entry["kind"] == "hooks"
                    }
                    self.assertEqual(hook_statuses, {"unchanged"})

            ag_hooks = json.loads((repo_dir / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            self.assertIn("user-lint", ag_hooks)
            self.assertIn("topdown-guard", ag_hooks)

            claude_cfg = json.loads(
                (repo_dir / ".claude" / "settings.json").read_text(encoding="utf-8")
            )
            self.assertEqual(claude_cfg["permissions"], {"allow": ["Read"]})
            self.assertEqual(claude_cfg["env"], {"FOO": "bar"})
            self.assertEqual(claude_cfg["model"], "claude-sonnet")
            self.assertIn("PreToolUse", claude_cfg["hooks"])
            post_entries = claude_cfg["hooks"]["PostToolUse"]
            self.assertEqual(len(post_entries), 2)
            self.assertEqual(post_entries[0]["hooks"][0]["command"], "echo custom")
            self.assertEqual(
                post_entries[1]["hooks"], [{"type": "command", "command": "topdown hook"}]
            )

            cursor_cfg = json.loads(
                (repo_dir / ".cursor" / "hooks.json").read_text(encoding="utf-8")
            )
            self.assertTrue(cursor_cfg["customFlag"])
            self.assertEqual(
                cursor_cfg["hooks"]["afterFileEdit"],
                [{"command": "prettier --write"}, {"command": "topdown hook"}],
            )

    def test_setup_malformed_json_prevalidation_aborts_before_any_writes(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            claude_settings = repo_dir / ".claude" / "settings.json"
            claude_settings.parent.mkdir(parents=True)
            claude_settings.write_text("{broken json", encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--agent",
                    "antigravity,claude",
                    "--home",
                    str(home_dir),
                    "--yes",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("settings.json", proc.stderr)
            self.assertFalse((repo_dir / ".agents").exists())
            self.assertEqual(claude_settings.read_text(encoding="utf-8"), "{broken json")

            claude_settings.write_text('{"hooks": []}', encoding="utf-8")
            bad_container_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--agent",
                    "antigravity,claude",
                    "--home",
                    str(home_dir),
                    "--yes",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(bad_container_proc.returncode, 2)
            self.assertIn("settings.json", bad_container_proc.stderr)
            self.assertFalse((repo_dir / ".agents").exists())

    def test_setup_requires_agent_or_yes_for_non_tty_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            bare_setup = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(bare_setup.returncode, 2)
            self.assertTrue(bare_setup.stderr.strip())
            self.assertEqual(list(repo_dir.iterdir()), [])

            bare_uninstall = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    "--uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(bare_uninstall.returncode, 2)
            self.assertTrue(bare_uninstall.stderr.strip())

            both_disabled = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--no-hooks",
                    "--no-skills",
                    "--yes",
                    "--home",
                    str(home_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(both_disabled.returncode, 2)
            self.assertTrue(both_disabled.stderr.strip())

            dry_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "setup",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                    "--dry-run",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr + dry_proc.stdout)
            dry_payload = json.loads(dry_proc.stdout)
            self.assertTrue(dry_payload["dry_run"])
            self.assertEqual(dry_payload["agents"], ["antigravity"])
            self.assertEqual(list(repo_dir.iterdir()), [])
            self.assertEqual(list(home_dir.iterdir()), [])

    def test_full_uninstall_cli_and_safety_guards(self) -> None:
        from topdown.shell.managed_docs import END_MARKER, START_MARKER

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            for scope in ("local", "global"):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "topdown",
                        "setup",
                        str(repo_dir),
                        "--scope",
                        scope,
                        "--agent",
                        "all",
                        "--home",
                        str(home_dir),
                        "--yes",
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)

            claude_path = repo_dir / ".claude" / "settings.json"
            claude_data = json.loads(claude_path.read_text(encoding="utf-8"))
            claude_data["permissions"] = {"allow": ["Bash"]}
            claude_data["hooks"]["PostToolUse"].insert(
                0, {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep"}]}
            )
            claude_path.write_text(json.dumps(claude_data, indent=2), encoding="utf-8")

            custom_skill = repo_dir / ".claude" / "skills" / "custom-user" / "SKILL.md"
            custom_skill.parent.mkdir(parents=True, exist_ok=True)
            custom_skill.write_text(
                "---\nname: custom-user\ndescription: keep me\n---\n", encoding="utf-8"
            )

            toml_path = repo_dir / "topdown.toml"
            toml_path.write_text('exclude_dirs = ["dist"]\n', encoding="utf-8")

            agents_md = repo_dir / "AGENTS.md"
            claude_md = repo_dir / "CLAUDE.md"
            corrupted_agents = f"# Repo Guide\n\n{START_MARKER}\norphan start\n"
            agents_md.write_text(corrupted_agents, encoding="utf-8")
            claude_md.write_text(
                f"# Claude Guide\n\n{START_MARKER}\n## Topdown Architecture Rules\n{END_MARKER}\n"
                f"\nKeep me.\n",
                encoding="utf-8",
            )

            non_tty_no_confirm = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(non_tty_no_confirm.returncode, 2)
            self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())

            corrupted_abort = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                    "--yes",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(corrupted_abort.returncode, 2)
            self.assertIn("AGENTS.md", corrupted_abort.stderr)
            self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())
            self.assertTrue((repo_dir / ".cursor" / "rules" / "topdown.mdc").is_file())

            agents_md.write_text(
                f"# Repo Guide\n\nKeep intro.\n\n{START_MARKER}\n## Topdown Architecture Rules\n"
                f"{END_MARKER}\n",
                encoding="utf-8",
            )

            dry_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                    "--dry-run",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr + dry_proc.stdout)
            dry_json = json.loads(dry_proc.stdout)
            self.assertEqual(dry_json["scope"], "all")
            self.assertTrue(dry_json["uninstall"])
            self.assertTrue(dry_json["dry_run"])
            self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())

            keep_block_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                    "--keep-agents-block",
                    "--yes",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                keep_block_proc.returncode, 0, msg=keep_block_proc.stderr + keep_block_proc.stdout
            )
            self.assertIn(START_MARKER, agents_md.read_text(encoding="utf-8"))
            from topdown.shell.setup_cmd import UNINSTALL_CLI_NOTE

            self.assertIn(UNINSTALL_CLI_NOTE, keep_block_proc.stdout)
            self.assertFalse((repo_dir / ".agents" / "hooks.json").exists())
            self.assertFalse((home_dir / ".gemini" / "config" / "hooks.json").exists())
            self.assertFalse((repo_dir / ".cursor" / "rules" / "topdown.mdc").exists())
            self.assertTrue(custom_skill.is_file())
            self.assertTrue(toml_path.is_file())

            full_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                    "--yes",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(full_proc.returncode, 0, msg=full_proc.stderr + full_proc.stdout)
            full_json = json.loads(full_proc.stdout)
            from topdown.shell.setup_cmd import UNINSTALL_CLI_NOTE

            self.assertIn(UNINSTALL_CLI_NOTE, full_json["notes"])
            self.assertEqual(agents_md.read_text(encoding="utf-8"), "# Repo Guide\n\nKeep intro.\n")
            self.assertEqual(claude_md.read_text(encoding="utf-8"), "# Claude Guide\n\nKeep me.\n")
            self.assertTrue(toml_path.is_file())

            claude_after = json.loads(claude_path.read_text(encoding="utf-8"))
            self.assertEqual(claude_after["permissions"], {"allow": ["Bash"]})
            self.assertEqual(
                claude_after["hooks"]["PostToolUse"],
                [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep"}]}],
            )
            cursor_after = json.loads(
                (repo_dir / ".cursor" / "hooks.json").read_text(encoding="utf-8")
            )
            self.assertEqual(cursor_after["version"], 1)
            self.assertNotIn("hooks", cursor_after)

            remove_cfg_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--home",
                    str(home_dir),
                    "--remove-config",
                    "--yes",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                remove_cfg_proc.returncode, 0, msg=remove_cfg_proc.stderr + remove_cfg_proc.stdout
            )
            self.assertFalse(toml_path.exists())

    def test_setup_and_uninstall_interactive_tty_paths_with_mocked_prompts(self) -> None:

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            with mock.patch("topdown.shell.setup_cmd.is_interactive_tty", return_value=True):
                with (
                    mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=None),
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf,
                ):
                    self.assertEqual(run_setup_cli([str(repo_dir), "--home", str(home_dir)]), 0)
                    self.assertIn("cancelled", out_buf.getvalue().lower())
                    self.assertEqual(list(repo_dir.iterdir()), [])
                    self.assertEqual(list(home_dir.iterdir()), [])

                with (
                    mock.patch(
                        "topdown.shell.setup_prompts.ask_checkbox", return_value=("antigravity",)
                    ),
                    mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
                    mock.patch("topdown.shell.setup_prompts.ask_confirm", side_effect=[True, True]),
                    mock.patch("topdown.shell.init_propose.ask_confirm", return_value=True),
                    mock.patch(
                        "topdown.shell.init_propose.ask_select", return_value="callers-first"
                    ),
                    mock.patch("sys.stdout", new_callable=io.StringIO),
                ):
                    self.assertEqual(run_setup_cli([str(repo_dir), "--home", str(home_dir)]), 0)
                    self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())

                with (
                    mock.patch(
                        "topdown.shell.setup_prompts.ask_checkbox",
                        return_value=("antigravity", "cursor"),
                    ),
                    mock.patch("topdown.shell.setup_prompts.ask_select", return_value="global"),
                    mock.patch("topdown.shell.setup_prompts.ask_confirm", side_effect=[True, True]),
                    mock.patch("topdown.shell.init_propose.ask_confirm", return_value=True),
                    mock.patch(
                        "topdown.shell.init_propose.ask_select", return_value="callers-first"
                    ),
                    mock.patch("sys.stdout", new_callable=io.StringIO),
                ):
                    self.assertEqual(run_setup_cli([str(repo_dir), "--home", str(home_dir)]), 0)
                    self.assertTrue((home_dir / ".gemini" / "config" / "hooks.json").is_file())
                    self.assertTrue((home_dir / ".cursor" / "hooks.json").is_file())

                with (
                    mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
                    mock.patch(
                        "topdown.shell.setup_prompts.ask_checkbox", return_value=("antigravity",)
                    ),
                    mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=False),
                    mock.patch("sys.stdout", new_callable=io.StringIO),
                ):
                    self.assertEqual(run_uninstall_cli([str(repo_dir), "--home", str(home_dir)]), 0)
                    self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())

                with (
                    mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
                    mock.patch(
                        "topdown.shell.setup_prompts.ask_checkbox", return_value=("antigravity",)
                    ),
                    mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True),
                    mock.patch("sys.stdout", new_callable=io.StringIO),
                ):
                    self.assertEqual(run_uninstall_cli([str(repo_dir), "--home", str(home_dir)]), 0)
                    self.assertFalse((repo_dir / ".agents" / "hooks.json").exists())
                    self.assertTrue((home_dir / ".gemini" / "config" / "hooks.json").is_file())

    def test_setup_no_tier_tags_writes_require_tier_tags_false(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            toml_path = repo_dir / "topdown.toml"
            toml_path.write_text(
                "[thresholds]\nmax_function_lines = 80\nrequire_tier_tags = true\n",
                encoding="utf-8",
            )
            base_args = [str(repo_dir), "--yes", "--agent", "claude", "--home", str(home_dir)]
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(run_setup_cli([*base_args, "--no-tier-tags"]), 0)
            text = toml_path.read_text(encoding="utf-8")
            self.assertIn("require_tier_tags = false", text)
            self.assertNotIn("require_tier_tags = true", text)
            self.assertIn("max_function_lines = 80", text)

            fresh_dir = repo_dir / "fresh"
            fresh_dir.mkdir()
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(
                    run_setup_cli(
                        [
                            str(fresh_dir),
                            "--yes",
                            "--agent",
                            "claude",
                            "--no-tier-tags",
                            "--home",
                            str(home_dir),
                        ]
                    ),
                    0,
                )
            self.assertEqual(
                (fresh_dir / "topdown.toml").read_text(encoding="utf-8"),
                "[thresholds]\nrequire_tier_tags = false\n",
            )

    def test_setup_without_tier_tags_flag_leaves_config_alone(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(
                    run_setup_cli(
                        [str(repo_dir), "--yes", "--agent", "claude", "--home", str(home_dir)]
                    ),
                    0,
                )
            self.assertFalse((repo_dir / "topdown.toml").exists())

    def test_setup_interactive_tier_tag_question_answer_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            with (
                mock.patch("topdown.shell.setup_cmd.is_interactive_tty", return_value=True),
                mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
                mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=("claude",)),
                mock.patch("topdown.shell.setup_prompts.ask_confirm", side_effect=[True, True]),
                mock.patch(
                    "topdown.shell.init_propose.ask_confirm", side_effect=[False, True]
                ) as confirm,
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
                mock.patch("sys.stdout", new_callable=io.StringIO),
            ):
                self.assertEqual(run_setup_cli([str(repo_dir), "--home", str(home_dir)]), 0)
            from topdown.shell.init_toml import TIER_TAG_QUESTION

            self.assertIn(
                TIER_TAG_QUESTION,
                [call.args[0] for call in confirm.call_args_list],
            )
            self.assertIn(
                "require_tier_tags = false",
                (repo_dir / "topdown.toml").read_text(encoding="utf-8"),
            )

    def test_scoped_or_agent_narrowed_uninstall_preserves_local_repo_files(self) -> None:
        from topdown.shell.harness_configs import sync_hook_json_file
        from topdown.shell.managed_docs import END_MARKER, START_MARKER

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)

            for scope in ("local", "global"):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "topdown",
                        "setup",
                        str(repo_dir),
                        "--scope",
                        scope,
                        "--agent",
                        "all",
                        "--home",
                        str(home_dir),
                        "--yes",
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)

            agents_md = repo_dir / "AGENTS.md"
            claude_md = repo_dir / "CLAUDE.md"
            toml_path = repo_dir / "topdown.toml"
            corrupted_agents = f"# Repo Guide\n\n{START_MARKER}\norphan start\n"
            claude_text = f"# Claude Guide\n\n{START_MARKER}\n## Topdown Rules\n{END_MARKER}\n"
            toml_text = 'exclude_dirs = ["dist"]\n'
            agents_md.write_text(corrupted_agents, encoding="utf-8")
            claude_md.write_text(claude_text, encoding="utf-8")
            toml_path.write_text(toml_text, encoding="utf-8")

            global_only = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--scope",
                    "global",
                    "--remove-config",
                    "--home",
                    str(home_dir),
                    "--yes",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(global_only.returncode, 0, msg=global_only.stderr + global_only.stdout)
            self.assertFalse((home_dir / ".gemini" / "config" / "hooks.json").exists())
            self.assertFalse((home_dir / ".gemini" / "config" / "skills" / "topdown").exists())
            self.assertFalse(
                (home_dir / ".gemini" / "config" / "skills" / "topdown-refactor").exists()
            )
            self.assertFalse((home_dir / ".claude" / "skills" / "topdown").exists())
            self.assertFalse((home_dir / ".claude" / "skills" / "topdown-refactor").exists())
            self.assertFalse((home_dir / ".cursor" / "skills" / "topdown").exists())
            self.assertFalse((home_dir / ".cursor" / "skills" / "topdown-refactor").exists())
            self.assertFalse((home_dir / ".agents" / "skills" / "topdown").exists())
            self.assertFalse((home_dir / ".agents" / "skills" / "topdown-refactor").exists())

            self.assertEqual(agents_md.read_text(encoding="utf-8"), corrupted_agents)
            self.assertEqual(claude_md.read_text(encoding="utf-8"), claude_text)
            self.assertEqual(toml_path.read_text(encoding="utf-8"), toml_text)
            self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())
            self.assertTrue((repo_dir / ".claude" / "settings.json").is_file())
            self.assertTrue((repo_dir / ".cursor" / "hooks.json").is_file())
            self.assertTrue((repo_dir / ".cursor" / "rules" / "topdown.mdc").is_file())
            self.assertTrue((repo_dir / ".agents" / "skills" / "topdown" / "SKILL.md").is_file())
            self.assertTrue(
                (repo_dir / ".agents" / "skills" / "topdown-refactor" / "SKILL.md").is_file()
            )

            with (
                mock.patch("topdown.shell.setup_cmd.is_interactive_tty", return_value=True),
                mock.patch("topdown.shell.setup_prompts.ask_select", return_value="global"),
                mock.patch(
                    "topdown.shell.setup_prompts.ask_checkbox",
                    return_value=("antigravity", "claude", "cursor", "generic"),
                ),
                mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True),
                mock.patch("sys.stdout", new_callable=io.StringIO),
            ):
                self.assertEqual(run_uninstall_cli([str(repo_dir), "--home", str(home_dir)]), 0)
            self.assertEqual(agents_md.read_text(encoding="utf-8"), corrupted_agents)
            self.assertEqual(claude_md.read_text(encoding="utf-8"), claude_text)
            self.assertTrue(toml_path.is_file())

            cursor_only = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "uninstall",
                    str(repo_dir),
                    "--agent",
                    "cursor",
                    "--remove-config",
                    "--home",
                    str(home_dir),
                    "--yes",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(cursor_only.returncode, 0, msg=cursor_only.stderr + cursor_only.stdout)
            self.assertFalse((repo_dir / ".cursor" / "rules" / "topdown.mdc").exists())
            self.assertFalse((repo_dir / ".cursor" / "skills" / "topdown").exists())
            self.assertFalse((repo_dir / ".cursor" / "skills" / "topdown-refactor").exists())
            self.assertEqual(agents_md.read_text(encoding="utf-8"), corrupted_agents)
            self.assertEqual(claude_md.read_text(encoding="utf-8"), claude_text)
            self.assertEqual(toml_path.read_text(encoding="utf-8"), toml_text)
            self.assertTrue((repo_dir / ".agents" / "hooks.json").is_file())
            self.assertTrue((repo_dir / ".claude" / "settings.json").is_file())
            self.assertTrue((repo_dir / ".agents" / "skills" / "topdown" / "SKILL.md").is_file())
            self.assertTrue(
                (repo_dir / ".agents" / "skills" / "topdown-refactor" / "SKILL.md").is_file()
            )

            for cmd in ("setup", "uninstall"):
                for empty_home_args in (["--home", ""], ["--home="]):
                    empty_proc = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "topdown",
                            cmd,
                            str(repo_dir),
                            *empty_home_args,
                            "--yes",
                        ],
                        cwd=str(ROOT_DIR),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                    )
                    self.assertEqual(empty_proc.returncode, 2)
                    self.assertTrue(empty_proc.stderr.strip())

            with self.assertRaises(ValueError):
                sync_hook_json_file(
                    "generic", repo_dir / "noop.json", uninstall=False, dry_run=True
                )

    def test_topdown_audit_skill_installs_only_where_it_can_be_hidden_and_uninstalls(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            claude_local = repo_dir / ".claude" / "skills" / "topdown-audit" / "SKILL.md"
            claude_global = home_dir / ".claude" / "skills" / "topdown-audit" / "SKILL.md"

            for scope in ("local", "global"):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "topdown",
                        "setup",
                        str(repo_dir),
                        "--scope",
                        scope,
                        "--agent",
                        "all",
                        "--home",
                        str(home_dir),
                        "--yes",
                        "--json",
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
                manifest = json.loads(proc.stdout)
                audit_rows = [
                    entry
                    for entry in manifest["actions"]
                    if entry["kind"] == "skill" and entry["path"].endswith("topdown-audit")
                ]
                self.assertEqual(
                    [entry["agent"] for entry in audit_rows], ["claude", "opencode"], msg=scope
                )

            self.assertIn("disable-model-invocation: true", claude_local.read_text("utf-8"))
            self.assertTrue(claude_global.is_file())
            for skills_root in (
                repo_dir / ".agents" / "skills",
                repo_dir / ".cursor" / "skills",
                home_dir / ".cursor" / "skills",
                home_dir / ".agents" / "skills",
                home_dir / ".gemini" / "config" / "skills",
            ):
                self.assertFalse((skills_root / "topdown-audit").exists(), msg=str(skills_root))

            for scope in ("local", "global"):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "topdown",
                        "uninstall",
                        str(repo_dir),
                        "--scope",
                        scope,
                        "--agent",
                        "claude",
                        "--home",
                        str(home_dir),
                        "--yes",
                        "--json",
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertFalse(claude_local.parent.exists())
            self.assertFalse(claude_global.parent.exists())
            self.assertFalse((repo_dir / ".claude" / "skills" / "topdown").exists())


if __name__ == "__main__":
    unittest.main()
