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


if __name__ == "__main__":
    unittest.main()
