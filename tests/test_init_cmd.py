import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


class TestInitCmd(unittest.TestCase):
    def test_init_detects_languages_dry_run_and_json_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "src").mkdir()
            (root / "dist").mkdir()
            (root / "src" / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            (root / "src" / "view.tsx").write_text("export function view() { return null; }\n", encoding="utf-8")
            (root / "AGENTS.md").write_text("# Existing\n", encoding="utf-8")

            dry_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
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
                ["core/base.md", "languages/python.md", "languages/typescript.md", "zones/frontend-ui.md"],
            )
            self.assertEqual(manifest["topdown_toml_status"], "would_create")
            self.assertEqual(manifest["existing_agent_files"], ["AGENTS.md"])
            self.assertIn("hooks", manifest["hook_snippet"])
            self.assertFalse((root / "topdown.toml").exists())

            create_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(create_proc.returncode, 0, msg=create_proc.stderr + create_proc.stdout)
            self.assertIn("topdown.toml:         created", create_proc.stdout)
            self.assertTrue((root / "topdown.toml").is_file())
            self.assertEqual((root / "AGENTS.md").read_text(encoding="utf-8"), "# Existing\n")
            self.assertIn("# require_tier_tags = true", (root / "topdown.toml").read_text(encoding="utf-8"))

            from engine.boundaries import load_boundary_config

            boundary_cfg, cfg_error = load_boundary_config(root, None)
            self.assertIsNone(cfg_error)
            self.assertIsNotNone(boundary_cfg)
            self.assertEqual(boundary_cfg.exclude_dirs, ("dist",))

            keep_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(keep_proc.returncode, 0, msg=keep_proc.stderr)
            self.assertIn("exists", json.loads(keep_proc.stdout)["topdown_toml_status"])

            force_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--force", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(force_proc.returncode, 0, msg=force_proc.stderr)
            self.assertEqual(json.loads(force_proc.stdout)["topdown_toml_status"], "overwritten")

    def test_init_parses_empty_excludes_and_rejects_bad_flags_or_missing_dir(self) -> None:
        from engine.boundaries import load_boundary_config

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
            (root / "global.d.ts").write_text("declare const x: number;\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["detected_languages"], ["go"])
            boundary_cfg, cfg_error = load_boundary_config(root, None)
            self.assertIsNone(cfg_error)
            self.assertIsNone(boundary_cfg)

        bad_flag = subprocess.run(
            [sys.executable, "-m", "engine.cli", "init", "--bogus"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(bad_flag.returncode, 2)
        self.assertIn("Usage:", bad_flag.stderr)

        missing_dir = subprocess.run(
            [sys.executable, "-m", "engine.cli", "init", "does-not-exist-dir-xyz"],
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
                "<script lang=\"ts\">\nexport function greet(): string { return 'hi'; }\n</script>\n<h1>Hello</h1>\n",
                encoding="utf-8",
            )

            json_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(json_proc.returncode, 0, msg=json_proc.stderr + json_proc.stdout)
            manifest = json.loads(json_proc.stdout)
            self.assertEqual(manifest["detected_languages"], ["typescript"])
            self.assertEqual(manifest["detected_frameworks"], ["svelte"])
            self.assertEqual(manifest["recommended_zones"], ["zones/svelte-state.md", "zones/frontend-ui.md"])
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
            self.assertIn(".svelte", steps_text)
            self.assertIn("engine.cli", steps_text)

            text_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn("Detected frameworks:  svelte", text_proc.stdout)
            self.assertIn("Recommended zones:    zones/svelte-state.md, zones/frontend-ui.md", text_proc.stdout)

            from engine.boundaries import load_boundary_config

            toml_text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertIn("# require_tier_tags = true", toml_text)
            boundary_cfg, cfg_error = load_boundary_config(root, None)
            self.assertIsNone(cfg_error)
            self.assertIsNone(boundary_cfg)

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
                [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            self.assertEqual(manifest["detected_languages"], ["typescript"])
            self.assertEqual(manifest["detected_frameworks"], ["svelte"])
            self.assertEqual(manifest["recommended_zones"], ["zones/svelte-state.md", "zones/frontend-ui.md"])

    def test_init_and_load_boundary_config_work_without_tree_sitter(self) -> None:
        from unittest import mock

        from engine import cli
        from engine.boundaries import load_boundary_config

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "app.py").write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
            (root / "App.svelte").write_text(
                "<script lang=\"ts\">\nexport function ok(): number { return 1; }\n</script>\n",
                encoding="utf-8",
            )
            with mock.patch.dict(sys.modules, {"tree_sitter_language_pack": None}):
                with mock.patch.object(sys, "argv", ["topdown", "init", str(root)]):
                    self.assertEqual(cli.main(), 0)
                boundary_cfg, cfg_error = load_boundary_config(root, None)
                self.assertIsNone(cfg_error)
                self.assertIsNone(boundary_cfg)
                section_toml = root / "section_tier.toml"
                section_toml.write_text("[boundaries]\nrequire_tier_tags = false\n", encoding="utf-8")
                section_cfg, section_err = load_boundary_config(root, section_toml)
                self.assertIsNone(section_err)
                self.assertIsNotNone(section_cfg)
                assert section_cfg is not None
                self.assertFalse(section_cfg.require_tier_tags)

    def test_init_discovers_verify_commands_without_creating_topdown_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "demo"\n\n[tool.pytest]\nminversion = "8.0"\n\n[tool.ruff]\nline-length = 100\n',
                encoding="utf-8",
            )
            (root / "package.json").write_text(
                json.dumps({
                    "name": "demo",
                    "scripts": {
                        "check": "svelte-check",
                        "test": "vitest",
                        "build": "vite build",
                    },
                }),
                encoding="utf-8",
            )
            (root / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8")

            dry_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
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
                [sys.executable, "-m", "engine.cli", "init", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn(f"  Suggested verify:     {'; '.join(expected_commands)}", text_proc.stdout)
            self.assertFalse((root / ".topdown").exists())

    def test_init_handles_malformed_manifests_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "tests").mkdir()
            (root / "pyproject.toml").write_text("[tool.pytest\nbad = = toml\n", encoding="utf-8")
            (root / "package.json").write_text('{"scripts": {"test": ', encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--json"],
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
                [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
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
            (root / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest --watch=false"}}),
                encoding="utf-8",
            )
            (root / "eslint.config.mjs").write_text("export default [];\n", encoding="utf-8")

            proc_b = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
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
                    [sys.executable, "-m", "engine.cli", "init", str(root), "--dry-run", "--json"],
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
                [sys.executable, "-m", "engine.cli", "init", str(lint_root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(lint_proc.returncode, 0, msg=lint_proc.stderr + lint_proc.stdout)
            self.assertEqual(json.loads(lint_proc.stdout)["suggested_verify_commands"], ["npm run lint"])

        with tempfile.TemporaryDirectory() as array_dir:
            array_root = Path(array_dir)
            (array_root / "package.json").write_text("[]", encoding="utf-8")
            array_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "init", str(array_root), "--dry-run", "--json"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(array_proc.returncode, 0, msg=array_proc.stderr + array_proc.stdout)
            self.assertEqual(json.loads(array_proc.stdout)["suggested_verify_commands"], [])
            self.assertFalse((array_root / ".topdown").exists())


if __name__ == "__main__":
    unittest.main()
