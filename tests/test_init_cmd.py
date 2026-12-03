import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


def _no_boundaries(root: Path) -> None:
    from topdown.shell.runner import load_effective_config

    cfg, cfg_error = load_effective_config(root, None)
    assert cfg_error is None, cfg_error
    assert cfg.boundaries.pure_dirs == () and cfg.boundaries.shell_dirs == ()
    assert not cfg.boundaries.exhaustive_dirs and cfg.exclude_dirs == ()


class TestInitCmd(unittest.TestCase):
    def test_init_detects_languages_dry_run_and_json_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src").mkdir()
            (root / "dist").mkdir()
            (root / "src" / "app.py").write_text(
                "def run() -> int:\n    return 1\n", encoding="utf-8"
            )
            (root / "src" / "view.tsx").write_text(
                "export function view() { return null; }\n", encoding="utf-8"
            )
            (root / "AGENTS.md").write_text("# Existing\n", encoding="utf-8")

            dry_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr + dry_proc.stdout)
            manifest = json.loads(dry_proc.stdout)
            self.assertEqual(manifest["detected_languages"], ["python", "typescript"])
            self.assertEqual(manifest["detected_frameworks"], [])
            self.assertEqual(manifest["recommended_zones"], ["zones/frontend-ui.md"])
            self.assertEqual(
                manifest["recommended_packs"],
                [
                    "core/base.md",
                    "languages/python.md",
                    "languages/typescript.md",
                    "zones/frontend-ui.md",
                ],
            )
            self.assertEqual(manifest["topdown_toml_status"], "would_create")
            self.assertEqual(manifest["existing_agent_files"], ["AGENTS.md"])
            self.assertEqual(
                manifest["hook_snippet"]["hooks"]["PostToolUse"][0]["hooks"][0]["command"],
                "topdown hook",
            )
            self.assertFalse((root / "topdown.toml").exists())

            create_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(create_proc.returncode, 0, msg=create_proc.stderr + create_proc.stdout)
            self.assertIn("topdown.toml:         created", create_proc.stdout)
            self.assertTrue((root / "topdown.toml").is_file())
            self.assertEqual((root / "AGENTS.md").read_text(encoding="utf-8"), "# Existing\n")
            self.assertIn(
                "require_tier_tags = false", (root / "topdown.toml").read_text(encoding="utf-8")
            )

            from topdown.shell.runner import load_effective_config

            loaded_cfg, cfg_error = load_effective_config(root, None)
            self.assertIsNone(cfg_error)
            self.assertEqual(loaded_cfg.exclude_dirs, ("dist",))
            self.assertFalse(loaded_cfg.thresholds.require_tier_tags)

            keep_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(keep_proc.returncode, 0, msg=keep_proc.stderr)
            self.assertIn("exists", json.loads(keep_proc.stdout)["topdown_toml_status"])

            force_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--force", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(force_proc.returncode, 0, msg=force_proc.stderr)
            self.assertEqual(json.loads(force_proc.stdout)["topdown_toml_status"], "overwritten")

    def test_init_parses_empty_excludes_and_rejects_bad_flags_or_missing_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
            (root / "global.d.ts").write_text("declare const x: number;\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["detected_languages"], ["go"])
            _no_boundaries(root)

        bad_flag = subprocess.run(
            [sys.executable, "-m", "topdown", "init", "--bogus"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(bad_flag.returncode, 2)
        self.assertIn("Usage:", bad_flag.stderr)

        missing_dir = subprocess.run(
            [sys.executable, "-m", "topdown", "init", "does-not-exist-dir-xyz"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(missing_dir.returncode, 2)
        self.assertIn("Directory not found", missing_dir.stderr)

    def test_init_detects_svelte_only_repo_and_recommends_zones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src").mkdir()
            (root / "src" / "App.svelte").write_text(
                "<script lang=\"ts\">\nexport function greet(): string { return 'hi'; }\n"
                "</script>\n<h1>Hello</h1>\n",
                encoding="utf-8",
            )

            json_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(json_proc.returncode, 0, msg=json_proc.stderr + json_proc.stdout)
            manifest = json.loads(json_proc.stdout)
            self.assertEqual(manifest["detected_languages"], ["typescript"])
            self.assertEqual(manifest["detected_frameworks"], ["svelte"])
            self.assertEqual(
                manifest["recommended_zones"], ["zones/svelte-state.md", "zones/frontend-ui.md"]
            )
            self.assertEqual(
                manifest["recommended_packs"],
                [
                    "core/base.md",
                    "languages/typescript.md",
                    "zones/svelte-state.md",
                    "zones/frontend-ui.md",
                ],
            )
            steps_text = "\n".join(manifest["next_steps"])
            self.assertIn("<script>", steps_text)
            self.assertIn("<script module>", steps_text)
            self.assertIn("markup/CSS/runes", steps_text)
            self.assertIn("Svelte script-only analysis", steps_text)
            self.assertIn("topdown", steps_text)

            text_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn("Detected frameworks:  svelte", text_proc.stdout)
            self.assertIn("Recommended zones:", text_proc.stdout)
            self.assertIn("zones/svelte-state.md", text_proc.stdout)
            self.assertIn("zones/frontend-ui.md", text_proc.stdout)

            toml_text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertIn("require_tier_tags = false", toml_text)
            _no_boundaries(root)

    def test_init_detects_svelte_rune_modules_and_deduplicates_frontend_zone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src" / "lib").mkdir(parents=True)
            (root / "src" / "lib" / "store.svelte.ts").write_text(
                "export class Counter { count = $state(0); }\n", encoding="utf-8"
            )
            (root / "src" / "lib" / "legacy.svelte.js").write_text(
                "export const state = { count: 0 };\n", encoding="utf-8"
            )
            (root / "src" / "Card.tsx").write_text(
                "export function Card() { return null; }\n", encoding="utf-8"
            )
            (root / "src" / "Badge.jsx").write_text(
                "export function Badge() { return null; }\n", encoding="utf-8"
            )

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            self.assertEqual(manifest["detected_languages"], ["typescript"])
            self.assertEqual(manifest["detected_frameworks"], ["svelte"])
            self.assertEqual(
                manifest["recommended_zones"], ["zones/svelte-state.md", "zones/frontend-ui.md"]
            )

    def test_init_and_load_config_work_without_tree_sitter(self) -> None:
        from unittest import mock

        from topdown.shell.cli import main_entry
        from topdown.shell.runner import load_effective_config

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "app.py").write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
            (root / "App.svelte").write_text(
                '<script lang="ts">\nexport function ok(): number { return 1; }\n</script>\n',
                encoding="utf-8",
            )
            with mock.patch.dict(
                sys.modules,
                {"tree_sitter_language_pack": None, "questionary": None},
            ):
                self.assertEqual(main_entry(["init", str(root)]), 0)
                _no_boundaries(root)
                section_toml = root / "section_tier.toml"
                section_toml.write_text(
                    "[boundaries]\nrequire_tier_tags = false\n", encoding="utf-8"
                )
                section_cfg, section_err = load_effective_config(root, section_toml)
                self.assertIsNone(section_err)
                self.assertFalse(section_cfg.thresholds.require_tier_tags)

    def test_init_discovers_verify_commands_without_creating_topdown_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "demo"\n\n[tool.pytest]\nminversion = "8.0"\n\n[tool.ruff]\n'
                "line-length = 100\n",
                encoding="utf-8",
            )
            (root / "package.json").write_text(
                json.dumps(
                    {
                        "name": "demo",
                        "scripts": {
                            "check": "svelte-check",
                            "test": "vitest",
                            "build": "vite build",
                        },
                    }
                ),
                encoding="utf-8",
            )
            (root / "Cargo.toml").write_text(
                '[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
            )

            dry_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr + dry_proc.stdout)
            manifest = json.loads(dry_proc.stdout)
            expected_commands = [
                "pytest",
                "ruff check .",
                "npm run check",
                "npm run test",
                "vitest run",
                "npm run build",
                "cargo test",
                "cargo clippy --all-targets",
            ]
            self.assertEqual(manifest["suggested_verify_commands"], expected_commands)
            self.assertFalse((root / ".topdown").exists())
            self.assertFalse((root / "topdown.toml").exists())

            text_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn(
                f"  Suggested verify:     {'; '.join(expected_commands)}", text_proc.stdout
            )
            self.assertFalse((root / ".topdown").exists())

    def test_init_handles_malformed_manifests_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "tests").mkdir()
            (root / "pyproject.toml").write_text("[tool.pytest\nbad = = toml\n", encoding="utf-8")
            (root / "package.json").write_text('{"scripts": {"test": ', encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            self.assertEqual(manifest["suggested_verify_commands"], [])
            self.assertFalse((root / ".topdown").exists())

    def test_init_discovers_unittest_oxlint_eslint_and_non_watch_vitest_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "tests").mkdir()
            (root / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest run"}}),
                encoding="utf-8",
            )
            (root / ".oxlintrc.json").write_text("{}", encoding="utf-8")

            proc_a = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc_a.returncode, 0, msg=proc_a.stderr + proc_a.stdout)
            self.assertEqual(
                json.loads(proc_a.stdout)["suggested_verify_commands"],
                [
                    'python3 -m unittest discover -s tests -p "test_*.py"',
                    "npm run test",
                    "npx oxlint .",
                ],
            )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "pyproject.toml").write_text(
                '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8"
            )
            (root / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest --watch=false"}}),
                encoding="utf-8",
            )
            (root / "eslint.config.mjs").write_text("export default [];\n", encoding="utf-8")

            proc_b = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc_b.returncode, 0, msg=proc_b.stderr + proc_b.stdout)
            self.assertEqual(
                json.loads(proc_b.stdout)["suggested_verify_commands"],
                ["pytest", "npm run test", "npx eslint ."],
            )

    def test_init_vitest_flag_variants_lint_suppression_and_json_array_package(self) -> None:
        cases = (
            ("vitest --run", ["npm run test"]),
            ("npm run check && vitest", ["npm run test", "vitest run"]),
            ("npm run check && vitest --run", ["npm run test"]),
            ("vitest && npm run posttest", ["npm run test", "vitest run"]),
        )
        for test_script, expected_cmds in cases:
            with tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                (root / "package.json").write_text(
                    json.dumps({"scripts": {"test": test_script}}),
                    encoding="utf-8",
                )
                proc = subprocess.run(
                    [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
                self.assertEqual(
                    json.loads(proc.stdout)["suggested_verify_commands"],
                    expected_cmds,
                    msg=f"test_script={test_script!r}",
                )

        with tempfile.TemporaryDirectory() as lint_dir:
            lint_root = Path(lint_dir)
            (lint_root / "package.json").write_text(
                json.dumps({"scripts": {"lint": "eslint src"}}),
                encoding="utf-8",
            )
            (lint_root / ".oxlintrc.json").write_text("{}", encoding="utf-8")
            lint_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(lint_root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(lint_proc.returncode, 0, msg=lint_proc.stderr + lint_proc.stdout)
            self.assertEqual(
                json.loads(lint_proc.stdout)["suggested_verify_commands"], ["npm run lint"]
            )

        with tempfile.TemporaryDirectory() as array_dir:
            array_root = Path(array_dir)
            (array_root / "package.json").write_text("[]", encoding="utf-8")
            array_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(array_root),
                    "--dry-run",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(array_proc.returncode, 0, msg=array_proc.stderr + array_proc.stdout)
            self.assertEqual(json.loads(array_proc.stdout)["suggested_verify_commands"], [])
            self.assertFalse((array_root / ".topdown").exists())

    def test_init_write_agents_alone_upserts_managed_block_without_setup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text(
                "def run() -> int:\n    return 1\n", encoding="utf-8"
            )
            (root / "AGENTS.md").write_text("# Existing\n\nCustom notes.\n", encoding="utf-8")
            (root / "topdown.toml").write_text(
                '[boundaries]\npure_dirs = ["src/domain"]\nshell_dirs = ["src/adapters"]\n',
                encoding="utf-8",
            )

            dry_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(root),
                    "--write-agents",
                    "--dry-run",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr + dry_proc.stdout)
            dry_manifest = json.loads(dry_proc.stdout)
            self.assertEqual(dry_manifest["agents_md_status"], "would_update")
            self.assertIsNone(dry_manifest["setup"])
            self.assertEqual(
                (root / "AGENTS.md").read_text(encoding="utf-8"), "# Existing\n\nCustom notes.\n"
            )

            apply_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--write-agents"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(apply_proc.returncode, 0, msg=apply_proc.stderr + apply_proc.stdout)
            agents_text = (root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("# Existing\n\nCustom notes.", agents_text)
            self.assertIn("<!-- TOPDOWN_START -->", agents_text)
            self.assertIn("<!-- TOPDOWN_END -->", agents_text)
            self.assertIn("pure_dirs=src/domain", agents_text)
            self.assertIn("shell_dirs=src/adapters", agents_text)
            self.assertFalse((root / ".agents").exists())
            self.assertFalse((root / ".claude").exists())

            repeat_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--write-agents", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(repeat_proc.returncode, 0, msg=repeat_proc.stderr + repeat_proc.stdout)
            self.assertEqual(json.loads(repeat_proc.stdout)["agents_md_status"], "unchanged")

    def test_init_yes_performs_full_local_onboarding_with_temp_home(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            root = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (root / "src").mkdir()
            (root / "tests").mkdir()
            (root / "src" / "app.py").write_text(
                "def run() -> int:\n    return 1\n", encoding="utf-8"
            )
            (root / "pyproject.toml").write_text(
                '[tool.pytest]\nminversion = "8.0"\n', encoding="utf-8"
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(root),
                    "--yes",
                    "--home",
                    str(home_dir),
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            self.assertEqual(manifest["topdown_toml_status"], "created")
            self.assertEqual(manifest["agents_md_status"], "created")
            self.assertEqual(manifest["setup"]["scope"], "local")
            self.assertEqual(manifest["setup"]["agents"], ["antigravity"])
            self.assertTrue((root / "topdown.toml").is_file())
            self.assertIn(
                "<!-- TOPDOWN_START -->", (root / "AGENTS.md").read_text(encoding="utf-8")
            )
            self.assertTrue((root / ".agents" / "hooks.json").is_file())
            self.assertTrue((root / ".agents" / "skills" / "topdown" / "SKILL.md").is_file())
            self.assertTrue((root / ".agents" / "skills" / "topdown-review" / "SKILL.md").is_file())
            self.assertEqual(list(home_dir.iterdir()), [])

            invalid_combo = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(root),
                    "--yes",
                    "--no-hooks",
                    "--no-skills",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(invalid_combo.returncode, 2)
            from topdown.shell.init_cmd import NO_FLAGS_MESSAGE

            self.assertIn(NO_FLAGS_MESSAGE, invalid_combo.stderr)

            empty_agents_file = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--agents-file="],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(empty_agents_file.returncode, 2)
            self.assertIn("--agents-file", empty_agents_file.stderr)

        with tempfile.TemporaryDirectory() as claude_tmp, tempfile.TemporaryDirectory() as home_tmp:
            claude_root = Path(claude_tmp)
            home_dir = Path(home_tmp)
            (claude_root / "app.py").write_text(
                "def ok() -> int:\n    return 1\n", encoding="utf-8"
            )
            (claude_root / "CLAUDE.md").write_text("# Claude Rules\n", encoding="utf-8")

            claude_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(claude_root),
                    "--yes",
                    "--home",
                    str(home_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(claude_proc.returncode, 0, msg=claude_proc.stderr + claude_proc.stdout)
            self.assertFalse((claude_root / "AGENTS.md").exists())
            claude_text = (claude_root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("# Claude Rules", claude_text)
            self.assertIn("<!-- TOPDOWN_START -->", claude_text)
            self.assertTrue((claude_root / ".claude" / "settings.json").is_file())
            self.assertTrue((claude_root / ".claude" / "skills" / "topdown" / "SKILL.md").is_file())

    def test_init_and_coverage_skip_harness_config_dirs_on_directory_walks(self) -> None:
        from topdown.shell.discovery import collect_supported_files

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
            (root / ".claude").mkdir()
            (root / ".claude" / "hook.py").write_text(
                "def hook() -> int:\n    return 1\n", encoding="utf-8"
            )
            (root / ".cursor" / "rules").mkdir(parents=True)
            (root / ".cursor" / "rules" / "helper.ts").write_text(
                "export const x = 1;\n", encoding="utf-8"
            )
            (root / ".codex").mkdir()
            (root / ".codex" / "script.py").write_text(
                "def codex() -> int:\n    return 2\n", encoding="utf-8"
            )

            targets, err = collect_supported_files((str(root),))
            self.assertIsNone(err)
            self.assertEqual(targets.files, (root / "main.go",))
            self.assertEqual(targets.unsupported_files, 0)

            explicit_targets, explicit_err = collect_supported_files(
                (str(root / ".claude" / "hook.py"),)
            )
            self.assertIsNone(explicit_err)
            self.assertEqual(explicit_targets.files, (root / ".claude" / "hook.py",))

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["detected_languages"], ["go"])

    def test_init_explicit_agent_or_scope_skips_prompts_and_honors_write_agents_only_when_requested(
        self,
    ) -> None:
        from unittest import mock

        from topdown.shell import cli

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            root = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")

            with (
                mock.patch("topdown.shell.init_cmd.is_interactive_tty", return_value=True),
                mock.patch(
                    "topdown.shell.init_cmd.ask_confirm",
                    side_effect=AssertionError("Should not prompt"),
                ),
                mock.patch.object(
                    sys,
                    "argv",
                    [
                        "topdown",
                        "init",
                        str(root),
                        "--agent",
                        "claude",
                        "--scope",
                        "local",
                        "--home",
                        str(home_dir),
                    ],
                ),
            ):
                self.assertEqual(cli.main_entry(), 0)

            self.assertTrue((root / "topdown.toml").is_file())
            self.assertFalse((root / "AGENTS.md").exists())
            self.assertFalse((root / "CLAUDE.md").exists())
            self.assertTrue((root / ".claude" / "settings.json").is_file())
            self.assertTrue((root / ".claude" / "skills" / "topdown" / "SKILL.md").is_file())

            dry_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(root),
                    "--agent=antigravity,cursor",
                    "--scope=global",
                    "--home",
                    str(home_dir),
                    "--write-agents",
                    "--no-skills",
                    "--dry-run",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr + dry_proc.stdout)
            manifest = json.loads(dry_proc.stdout)
            self.assertEqual(manifest["agents_md_status"], "would_create")
            self.assertEqual(manifest["setup"]["scope"], "global")
            self.assertEqual(manifest["setup"]["agents"], ["antigravity", "cursor"])
            self.assertTrue(all(entry["kind"] == "hooks" for entry in manifest["setup"]["actions"]))
            self.assertFalse((root / "AGENTS.md").exists())

    def test_init_interactive_walkthrough_via_mocked_prompts_including_cancel_and_corrupted_marker(
        self,
    ) -> None:
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from unittest import mock

        from topdown.shell import cli
        from topdown.shell.setup_support import SetupOptions

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            root = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")

            cancel_out = io.StringIO()
            with (
                mock.patch("topdown.shell.init_cmd.ask_confirm", return_value=None),
                mock.patch("topdown.shell.init_propose.ask_confirm", return_value=None),
                mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                mock.patch.object(
                    sys,
                    "argv",
                    ["topdown", "init", str(root), "--interactive", "--home", str(home_dir)],
                ),
                redirect_stdout(cancel_out),
            ):
                self.assertEqual(cli.main_entry(), 0)
            self.assertIn("Setup cancelled", cancel_out.getvalue())
            self.assertFalse((root / "AGENTS.md").exists())
            self.assertFalse((root / ".agents").exists())

            chosen_setup = SetupOptions(
                target_dir=root,
                scope="local",
                agents=("antigravity",),
                install_hooks=True,
                install_skills=True,
                uninstall=False,
                dry_run=False,
                yes=False,
                as_json=False,
                home_dir=home_dir,
            )
            happy_out = io.StringIO()
            with (
                mock.patch("topdown.shell.init_cmd.ask_confirm", side_effect=[True, True]),
                mock.patch("topdown.shell.init_propose.ask_confirm", return_value=True),
                mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
                mock.patch(
                    "topdown.shell.init_cmd.prompt_interactive_setup", return_value=chosen_setup
                ),
                mock.patch.object(
                    sys,
                    "argv",
                    ["topdown", "init", str(root), "--interactive", "--home", str(home_dir)],
                ),
                redirect_stdout(happy_out),
            ):
                self.assertEqual(cli.main_entry(), 0)
            self.assertIn(
                "<!-- TOPDOWN_START -->", (root / "AGENTS.md").read_text(encoding="utf-8")
            )
            self.assertTrue((root / ".agents" / "hooks.json").is_file())
            self.assertIn("topdown setup", happy_out.getvalue())

        with tempfile.TemporaryDirectory() as bad_tmp, tempfile.TemporaryDirectory() as home_tmp:
            bad_root = Path(bad_tmp)
            home_dir = Path(home_tmp)
            (bad_root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            (bad_root / "AGENTS.md").write_text(
                "<!-- TOPDOWN_START -->\nbroken\n", encoding="utf-8"
            )

            bad_err = io.StringIO()
            with (
                mock.patch.object(
                    sys,
                    "argv",
                    ["topdown", "init", str(bad_root), "--yes", "--home", str(home_dir)],
                ),
                redirect_stderr(bad_err),
            ):
                self.assertEqual(cli.main_entry(), 2)
            self.assertIn("Corrupted", bad_err.getvalue())
            self.assertFalse((bad_root / "topdown.toml").exists())
            self.assertFalse((bad_root / ".agents").exists())

            interactive_err = io.StringIO()
            with (
                mock.patch("topdown.shell.init_cmd.ask_confirm", return_value=True),
                mock.patch("topdown.shell.init_propose.ask_confirm", return_value=True),
                mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
                mock.patch(
                    "topdown.shell.init_cmd.prompt_interactive_setup",
                    side_effect=AssertionError("Should abort before setup"),
                ),
                mock.patch.object(
                    sys,
                    "argv",
                    ["topdown", "init", str(bad_root), "--interactive", "--home", str(home_dir)],
                ),
                redirect_stderr(interactive_err),
            ):
                self.assertEqual(cli.main_entry(), 2)
            self.assertIn("Corrupted", interactive_err.getvalue())
            self.assertFalse((bad_root / ".agents").exists())

    def test_init_interactive_no_hooks_no_skills_fails_fast_and_preserves_nested_agents_file(
        self,
    ) -> None:
        import io
        from contextlib import redirect_stderr
        from unittest import mock

        from topdown.shell import cli

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            root = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")

            err_buf = io.StringIO()
            with (
                mock.patch(
                    "topdown.shell.init_cmd.ask_confirm",
                    side_effect=AssertionError("Should fail before prompting"),
                ),
                mock.patch.object(
                    sys,
                    "argv",
                    [
                        "topdown",
                        "init",
                        str(root),
                        "--interactive",
                        "--no-hooks",
                        "--no-skills",
                        "--home",
                        str(home_dir),
                    ],
                ),
                redirect_stderr(err_buf),
            ):
                self.assertEqual(cli.main_entry(), 2)
            from topdown.shell.init_cmd import NO_FLAGS_MESSAGE

            self.assertIn(NO_FLAGS_MESSAGE, err_buf.getvalue())
            self.assertFalse((root / "topdown.toml").exists())
            self.assertFalse((root / "AGENTS.md").exists())

            nested_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(root),
                    "--write-agents",
                    "--agents-file",
                    "docs/AGENTS.md",
                    "--dry-run",
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(nested_proc.returncode, 0, msg=nested_proc.stderr + nested_proc.stdout)
            nested_manifest = json.loads(nested_proc.stdout)
            self.assertEqual(nested_manifest["agents_md_file"], "docs/AGENTS.md")


class TestInitLevelProposals(unittest.TestCase):
    def test_init_yes_writes_levels(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            root = Path(repo_tmp)
            (root / "src").mkdir()
            (root / "src" / "order.py").write_text(_order_violation_source(), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "init",
                    str(root),
                    "--yes",
                    "--no-hooks",
                    "--home",
                    home_tmp,
                    "--json",
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            toml_text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertIn('"CANON-01/order" = "warn"', toml_text)

    def test_init_plain_run_proposes_levels_without_writing_them(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "src").mkdir()
            (root / "src" / "order.py").write_text(_order_violation_source(), encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            proposal = manifest["proposed_levels"]["CANON-01/order"]
            self.assertEqual(proposal["level"], "warn")
            self.assertGreater(proposal["per_kloc"], 5.0)
            self.assertEqual(manifest["scan"]["files"], 1)
            self.assertFalse((root / "topdown.toml").exists())

    def test_init_text_prints_scan_line_and_proposed_levels(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "src").mkdir()
            (root / "src" / "order.py").write_text(_order_violation_source(), encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertIn("  Scan: 1 files", proc.stdout)
            self.assertIn("treated as tests", proc.stdout)
            self.assertIn('"CANON-01/order" = "warn"', proc.stdout)

    def test_init_scan_skips_docc_bundles_like_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            bundle = root / "Sources" / "Demo.docc"
            bundle.mkdir(parents=True)
            (bundle / "snippet.swift").write_text("func demo() -> Int { 1 }\n", encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            self.assertEqual(manifest["detected_languages"], ["python"])
            self.assertEqual(manifest["scan"]["files"], 1)


class TestInitTierTagsAndWorkspace(unittest.TestCase):
    def test_no_tier_tags_flag_writes_false_and_default_is_written_off(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from topdown.shell import cli

        for flags, expected in ((["--no-tier-tags"], "false"), ([], "false")):
            with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home:
                root = Path(repo_tmp)
                (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
                argv = ["topdown", "init", str(root), "--yes", "--no-hooks", "--home", home, *flags]
                with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main_entry(), 0)
                toml_text = (root / "topdown.toml").read_text(encoding="utf-8")
                self.assertIn(f"require_tier_tags = {expected}", toml_text)

    def test_propose_settings_asks_tier_question_unless_flag_answers_it(self) -> None:
        from unittest import mock

        from topdown.shell.init_propose import propose_settings
        from topdown.shell.init_scan import scan_repo_layout
        from topdown.shell.init_toml import TIER_TAG_QUESTION, StarterSettings

        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            scan = scan_repo_layout(root)
            with (
                mock.patch("topdown.shell.init_propose.ask_confirm", return_value=True) as asked,
                mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
            ):
                settings = propose_settings(scan, StarterSettings(), force=False)
            self.assertIn(TIER_TAG_QUESTION, [call.args[0] for call in asked.call_args_list])
            self.assertTrue(settings.require_tier_tags)
            with (
                mock.patch("topdown.shell.init_propose.ask_confirm", return_value=True) as asked,
                mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
            ):
                flagged = propose_settings(
                    scan, StarterSettings(require_tier_tags=False), force=False, tier_tags=False
                )
            self.assertNotIn(TIER_TAG_QUESTION, [call.args[0] for call in asked.call_args_list])
            self.assertFalse(flagged.require_tier_tags)

    def test_interactive_tier_question_defaults_to_no(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from topdown.shell.init_propose import propose_settings
        from topdown.shell.init_scan import scan_repo_layout
        from topdown.shell.init_toml import TIER_TAG_QUESTION, StarterSettings

        defaults: dict[str, bool] = {}

        def answer(message: str, *, default: bool = True) -> bool:
            defaults[message] = default
            return default

        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            scan = scan_repo_layout(root)
            with (
                mock.patch("topdown.shell.init_propose.ask_confirm", side_effect=answer),
                mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
                redirect_stdout(io.StringIO()),
            ):
                settings = propose_settings(scan, StarterSettings(), force=False)
        self.assertIs(defaults[TIER_TAG_QUESTION], False)
        self.assertFalse(settings.require_tier_tags)

    def test_set_tier_tags_text_turns_off_inserts_table_and_keeps_other_text(self) -> None:
        from topdown.shell.init_toml import set_tier_tags_text

        self.assertEqual(
            set_tier_tags_text("", enabled=False), "[thresholds]\nrequire_tier_tags = false\n"
        )
        self.assertEqual(
            set_tier_tags_text(
                "[thresholds]\nrequire_tier_tags = true\n[rules]\nx = 1\n", enabled=False
            ),
            "[thresholds]\nrequire_tier_tags = false\n[rules]\nx = 1\n",
        )
        self.assertEqual(
            set_tier_tags_text("[rules]\nx = 1\n", enabled=False),
            "[rules]\nx = 1\n\n[thresholds]\nrequire_tier_tags = false\n",
        )
        # The key is always written (never left to the default), so a default change shows.
        self.assertEqual(
            set_tier_tags_text("[rules]\nx = 1\n", enabled=True),
            "[rules]\nx = 1\n\n[thresholds]\nrequire_tier_tags = true\n",
        )

    def test_scopes_bun_workspaces(self) -> None:
        from topdown.shell.init_scan import detect_workspace_packages

        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            workspaces = {"packages": ["packages/*", "!packages/skip"]}
            (root / "package.json").write_text(json.dumps({"workspaces": workspaces}), "utf-8")
            for name in ("a", "b", "skip"):
                (root / "packages" / name).mkdir(parents=True)
            self.assertEqual(detect_workspace_packages(root), ("packages/a", "packages/b"))

    def test_scopes_cargo_members(self) -> None:
        from topdown.shell.init_scan import detect_workspace_packages

        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/*"]\n', "utf-8")
            for name in ("core", "cli"):
                (root / "crates" / name).mkdir(parents=True)
            self.assertEqual(detect_workspace_packages(root), ("crates/cli", "crates/core"))

    def test_scopes_pnpm_workspace_globs_and_drops_missing_dirs(self) -> None:
        from topdown.shell.init_scan import detect_workspace_packages

        with tempfile.TemporaryDirectory() as repo_tmp:
            root = Path(repo_tmp)
            (root / "pnpm-workspace.yaml").write_text(
                'packages:\n  - "apps/*"\n  - \'libs/core\' # shared\n  - "missing/*"\n', "utf-8"
            )
            (root / "apps" / "web").mkdir(parents=True)
            (root / "libs" / "core").mkdir(parents=True)
            self.assertEqual(detect_workspace_packages(root), ("apps/web", "libs/core"))

    def test_init_writes_workspace_table_for_detected_packages(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from topdown.shell import cli

        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home:
            root = Path(repo_tmp)
            (root / "package.json").write_text(
                json.dumps({"workspaces": ["packages/*"]}), encoding="utf-8"
            )
            (root / "packages" / "a").mkdir(parents=True)
            (root / "packages" / "a" / "mod.py").write_text(
                "def run() -> int:\n    return 1\n", encoding="utf-8"
            )
            out = io.StringIO()
            argv = ["topdown", "init", str(root), "--yes", "--no-hooks", "--home", home]
            with mock.patch.object(sys, "argv", argv), redirect_stdout(out):
                self.assertEqual(cli.main_entry(), 0)
            toml_text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertIn('[workspace]\npackages = ["packages/a"]\ninherit = true\n', toml_text)
            self.assertIn("Package configs", out.getvalue())
            self.assertIn("pkg/topdown.toml", out.getvalue())


def _order_violation_source() -> str:
    """Ten callers defined below their callees (CANON-01/order), padded to about one kloc."""
    pairs = "".join(
        f"# [L3] Leaf {idx}\ndef leaf_{idx}() -> int:\n    return {idx}\n\n\n"
        f"# [L2] Caller {idx}\ndef caller_{idx}() -> int:\n    return leaf_{idx}()\n\n\n"
        for idx in range(10)
    )
    padding = "".join(f"VALUE_{idx} = {idx}\n" for idx in range(950))
    return pairs + padding


class TestStarterTomlHonesty(unittest.TestCase):
    def _starter_text(self) -> str:
        from tests.unit._oracle import run_cli

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text(
                "def run() -> int:\n    return 1\n", encoding="utf-8"
            )
            proc = run_cli("init", ".", "--yes", "--no-hooks", cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return (root / "topdown.toml").read_text(encoding="utf-8")

    def test_no_max_nesting_depth(self) -> None:
        text = self._starter_text()
        self.assertFalse(any(line.startswith("max_nesting_depth") for line in text.splitlines()))
        self.assertIn("max_function_lines = 80", text)

    def test_no_config_disable_hint(self) -> None:
        self.assertNotIn("config disable", self._starter_text())

    def test_init_next_steps_never_suggest_disabling_rules(self) -> None:
        from tests.unit._oracle import run_cli

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text(
                "def run() -> int:\n    return 1\n", encoding="utf-8"
            )
            proc = run_cli("init", ".", "--dry-run", "--json", cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        manifest = json.loads(proc.stdout)
        self.assertTrue(any("config show" in step for step in manifest["next_steps"]))
        self.assertNotIn("config disable", proc.stdout)

    def test_starter_nesting_band_is_default(self) -> None:
        from topdown.core.config import load_config_from_toml

        starter = load_config_from_toml(self._starter_text(), "")[0]
        default = load_config_from_toml("", "")[0]
        self.assertEqual(
            starter.thresholds.bands.base["nesting_depth"],
            default.thresholds.bands.base["nesting_depth"],
        )

    def test_legacy_max_nesting_depth_still_loads(self) -> None:
        from topdown.core.config import load_config_from_toml

        config, error = load_config_from_toml("[thresholds]\nmax_nesting_depth = 3\n", "")
        self.assertIsNone(error)
        self.assertEqual(config.thresholds.bands.base["nesting_depth"].target, 3)


class TestManagedBlockOrder(unittest.TestCase):
    def _init(self, root: Path) -> tuple[subprocess.CompletedProcess[str], str]:
        from tests.unit._oracle import run_cli

        (root / "src").mkdir()
        (root / "src" / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        proc = run_cli("init", ".", "--yes", "--no-hooks", "--write-agents", cwd=root)
        agents = root / "AGENTS.md"
        return proc, agents.read_text(encoding="utf-8") if agents.is_file() else ""

    def test_existing_config_order_reaches_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(
                'order = "callees-first"\nrequire_tier_tags = false\n', encoding="utf-8"
            )
            proc, agents = self._init(root)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("this project: callees-first", agents)

    def test_fresh_init_uses_starter_order(self) -> None:
        import tomllib

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc, agents = self._init(root)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            written = tomllib.loads((root / "topdown.toml").read_text(encoding="utf-8"))
            self.assertIn(f"this project: {written.get('order', 'callers-first')}", agents)

    def test_invalid_existing_toml_still_writes_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("order = 7\n", encoding="utf-8")
            proc, agents = self._init(root)
            self.assertNotIn("Traceback", proc.stderr)
            if agents:
                self.assertIn("this project: callers-first", agents)


class TestInitNoticesAndWrittenOrder(unittest.TestCase):
    def test_no_boundary_folders_prints_the_boundaries_off_note(self) -> None:
        from topdown.shell.init_propose import BOUNDARIES_OFF_NOTE, summary_block
        from topdown.shell.init_toml import StarterSettings

        with tempfile.TemporaryDirectory() as tmp:
            lines = summary_block(Path(tmp), "created", StarterSettings(), ())
        self.assertIn(f"  {BOUNDARIES_OFF_NOTE}", lines)

    def test_a_kept_config_reports_no_order_written(self) -> None:
        from topdown.shell.init_scan import scan_repo_layout
        from topdown.shell.init_toml import StarterSettings, build_init_manifest

        with tempfile.TemporaryDirectory() as tmp:
            scan = scan_repo_layout(Path(tmp))
            kept = build_init_manifest(scan, "exists (kept)", StarterSettings())
            created = build_init_manifest(scan, "created", StarterSettings())
        self.assertIsNone(kept["order"]["written"])
        self.assertEqual(created["order"]["written"], StarterSettings().order)


if __name__ == "__main__":
    unittest.main()
