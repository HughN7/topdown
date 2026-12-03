import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


class TestVerifyDiscovery(unittest.TestCase):
    def test_discovers_verify_and_dead_code_across_five_languages(self) -> None:
        from topdown.shell.verify_discovery import (
            discover_dead_code_commands,
            discover_verify_commands,
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "pyproject.toml").write_text(
                "[tool.pytest.ini_options]\n[tool.ruff]\n[tool.vulture]\n", encoding="utf-8"
            )
            (root / "package.json").write_text(
                '{"scripts":{"check":"svelte-check","test":"vitest"},"devDependencies":{"knip":"^5.0.0"}}',
                encoding="utf-8",
            )
            (root / ".oxlintrc.json").write_text("{}", encoding="utf-8")
            (root / "Cargo.toml").write_text('[package]\nname = "demo"\n', encoding="utf-8")
            (root / "Package.swift").write_text("// swift-tools-version:5.9\n", encoding="utf-8")
            (root / ".swiftlint.yml").write_text("disabled_rules: []\n", encoding="utf-8")
            (root / ".periphery.yml").write_text("retain_public: true\n", encoding="utf-8")
            (root / "go.mod").write_text("module example.com/demo\n", encoding="utf-8")
            (root / ".golangci.yaml").write_text("run:\n  timeout: 2m\n", encoding="utf-8")

            verify = discover_verify_commands(root)
            for expected in (
                "pytest",
                "ruff check .",
                "vulture .",
                "npm run check",
                "npm run test",
                "vitest run",
                "npx oxlint .",
                "npx knip",
                "cargo test",
                "cargo clippy --all-targets",
                "swift test",
                "swiftlint --strict",
                "periphery scan",
                "go test ./...",
                "go vet ./...",
                "golangci-lint run",
            ):
                self.assertIn(expected, verify)

            self.assertEqual(
                discover_dead_code_commands(root),
                (
                    "vulture .",
                    "npx knip",
                    "cargo clippy --all-targets",
                    "periphery scan",
                    "golangci-lint run",
                ),
            )

    def test_node_knip_script_dedup_and_malformed_manifests(self) -> None:
        from topdown.shell.verify_discovery import (
            discover_dead_code_commands,
            discover_verify_commands,
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "package.json").write_text(
                '{"scripts":{"lint":"npx knip && oxlint ."},"knip":{"entry":["src/index.ts"]}}',
                encoding="utf-8",
            )
            (root / "knip.jsonc").write_text("{}", encoding="utf-8")
            self.assertEqual(discover_verify_commands(root), ("npm run lint",))
            self.assertEqual(discover_dead_code_commands(root), ())

            (root / "pyproject.toml").write_text("invalid = [toml", encoding="utf-8")
            (root / "package.json").write_text("{bad json", encoding="utf-8")
            self.assertEqual(discover_verify_commands(root), ())

    def test_node_knip_script_and_config_variants(self) -> None:
        from topdown.shell.verify_discovery import (
            discover_dead_code_commands,
            discover_verify_commands,
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "package.json").write_text(
                '{"scripts":{"knip":"knip --production"}}',
                encoding="utf-8",
            )
            self.assertEqual(discover_verify_commands(root), ("npm run knip",))
            self.assertEqual(discover_dead_code_commands(root), ("npm run knip",))

        for config_name in ("knip.json", "knip.ts", "knip.config.ts"):
            with tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                (root / "package.json").write_text(
                    '{"scripts":{"custom":"knip"}}', encoding="utf-8"
                )
                (root / config_name).write_text("", encoding="utf-8")
                self.assertEqual(discover_verify_commands(root), ("npx knip",), msg=config_name)
                self.assertEqual(discover_dead_code_commands(root), ("npx knip",), msg=config_name)

    def test_go_golangci_yml_and_path_named_like_subcommand_is_checked(self) -> None:
        from topdown.shell.init_scan import discover_verify_commands as init_reexport
        from topdown.shell.verify_discovery import (
            discover_dead_code_commands,
            discover_verify_commands,
        )

        self.assertIs(init_reexport, discover_verify_commands)

        with tempfile.TemporaryDirectory() as tmp_dir:
            subcommand_named_dir = Path(tmp_dir) / "init"
            subcommand_named_dir.mkdir()
            (subcommand_named_dir / "ok.py").write_text(
                "# [L3]\ndef ok() -> int:\n    return 1\n", encoding="utf-8"
            )
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--json", "init/"],
                cwd=tmp_dir,
                env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["violations"], [])

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / ".golangci.yml").write_text(
                "linters:\n  enable:\n    - unused\n", encoding="utf-8"
            )
            self.assertEqual(discover_verify_commands(root), ("golangci-lint run",))
            self.assertEqual(discover_dead_code_commands(root), ("golangci-lint run",))


class TestVerifyFileLimits(unittest.TestCase):
    def test_a_package_json_over_one_megabyte_is_ignored(self) -> None:
        from topdown.shell.verify_discovery import discover_verify_commands

        head = '{"scripts":{"lint":"npx knip && oxlint ."}'
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "package.json").write_text(head + "}", encoding="utf-8")
            self.assertEqual(discover_verify_commands(root), ("npm run lint",))
            padding = "x" * (1024 * 1024)
            (root / "package.json").write_text(head + ',"pad":"' + padding + '"}', encoding="utf-8")
            self.assertEqual(discover_verify_commands(root), ())

    def test_a_package_json_linked_from_outside_the_project_is_ignored(self) -> None:
        from topdown.shell.verify_discovery import discover_verify_commands

        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp_dir)
            target = Path(outside) / "package.json"
            target.write_text('{"scripts":{"lint":"npx knip && oxlint ."}}', encoding="utf-8")
            (root / "package.json").symlink_to(target)
            self.assertEqual(discover_verify_commands(root), ())


if __name__ == "__main__":
    unittest.main()
