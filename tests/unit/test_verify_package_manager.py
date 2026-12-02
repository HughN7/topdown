"""Package manager and deno task discovery for verify commands (wave 11, item 5)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from topdown.shell.verify_discovery import discover_verify_commands, package_manager


def _write_package(root: Path, data: object) -> None:
    (root / "package.json").write_text(json.dumps(data), encoding="utf-8")


class PackageManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_package_manager_field_beats_lockfile(self) -> None:
        _write_package(self.root, {"packageManager": "yarn@4.1.0"})
        (self.root / "pnpm-lock.yaml").write_text("", encoding="utf-8")
        name, notes = package_manager(self.root)
        self.assertEqual(name, "yarn")
        self.assertIn("packageManager says yarn but lockfile is pnpm", " ".join(notes))

    def test_packagemanager_vs_lockfile_conflict_prints_note(self) -> None:
        _write_package(self.root, {"packageManager": "pnpm@9"})
        (self.root / "package-lock.json").write_text("{}", encoding="utf-8")
        name, notes = package_manager(self.root)
        self.assertEqual(name, "pnpm")
        self.assertEqual(notes, ("packageManager says pnpm but lockfile is npm",))

    def test_several_lockfiles_listed(self) -> None:
        (self.root / "package-lock.json").write_text("{}", encoding="utf-8")
        (self.root / "yarn.lock").write_text("", encoding="utf-8")
        name, notes = package_manager(self.root)
        self.assertEqual(name, "npm")
        self.assertEqual(len(notes), 1)
        self.assertIn("several lockfiles", notes[0])
        self.assertIn("package-lock.json", notes[0])
        self.assertIn("yarn.lock", notes[0])

    def test_no_lockfile_defaults_npm(self) -> None:
        _write_package(self.root, {"scripts": {"test": "x"}})
        self.assertEqual(package_manager(self.root), ("npm", ()))

    def test_corrupt_package_json_no_crash(self) -> None:
        (self.root / "package.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(package_manager(self.root), ("npm", ()))
        self.assertEqual(discover_verify_commands(self.root), ())

    def test_hostile_package_manager_values_never_reach_commands(self) -> None:
        hostile = ("npm; rm -rf ~", 5, ["pnpm"], "deno@1", "pnpm@9 && curl evil")
        for value in hostile:
            with self.subTest(value=value):
                _write_package(self.root, {"packageManager": value, "scripts": {"test": "x"}})
                name, _ = package_manager(self.root)
                self.assertIn(name, {"npm", "pnpm", "yarn", "bun"})
                commands = discover_verify_commands(self.root)
                self.assertTrue(all(";" not in cmd and "curl" not in cmd for cmd in commands))

    def test_pnpm_yarn_and_bun_run_their_own_scripts(self) -> None:
        cases = (("pnpm@9", "pnpm run test"), ("yarn@4", "yarn test"), ("bun@1", "bun run test"))
        for field, expected in cases:
            with self.subTest(field=field):
                _write_package(self.root, {"packageManager": field, "scripts": {"test": "x"}})
                self.assertIn(expected, discover_verify_commands(self.root))

    def test_deno_tasks_use_deno_task(self) -> None:
        (self.root / "deno.json").write_text(
            json.dumps({"tasks": {"test": "deno test", "check": "deno check"}}), encoding="utf-8"
        )
        commands = discover_verify_commands(self.root)
        self.assertIn("deno task test", commands)
        self.assertIn("deno task check", commands)

    def test_deno_jsonc_with_comments_is_skipped_quietly(self) -> None:
        (self.root / "deno.jsonc").write_text(
            '{\n  // tasks below\n  "tasks": {"test": "deno test"}\n}\n', encoding="utf-8"
        )
        self.assertEqual(discover_verify_commands(self.root), ())


if __name__ == "__main__":
    unittest.main()
