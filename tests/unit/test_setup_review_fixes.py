"""Wave 11 review fixes for setup and init: coverage text, no setup scan, filtered proposals."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from topdown.core.config import load_config_from_toml
from topdown.shell.init_cmd import InitOptions, run_init
from topdown.shell.init_propose import config_status_lines
from topdown.shell.setup_cmd import SetupOptions, run_setup
from topdown.shell.verify_discovery import (
    discover_verify_commands,
    discover_verify_notes,
    run_script_command,
)

SCAN_FUNCTIONS = (
    "topdown.shell.init_scan.scan_repo_layout",
    "topdown.shell.init_scan.classify_source_path",
    "topdown.shell.init_cmd.scan_repo_layout",
)
OFF_IO = '[rules]\n"CANON-02/io-import" = false\n'
PURE_CORE = '[boundaries]\npure_dirs = ["core"]\n'
STAY_OFF = "Boundary checks stay off until pure_dirs or shell_dirs is set in topdown.toml."
PY_SOURCE = "import subprocess\n\n\ndef run():\n    return subprocess.run(['ls'])\n"


def _capture(call: object) -> tuple[object, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = call()  # type: ignore[operator]
    return result, buf.getvalue()


class _RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "core").mkdir()
        (self.root / "core" / "model.py").write_text(PY_SOURCE, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_toml(self, text: str) -> None:
        (self.root / "topdown.toml").write_text(text, encoding="utf-8")

    def setup_out(self, **overrides: object) -> tuple[int, str]:
        options = SetupOptions(
            target_dir=self.root,
            home_dir=self.root / "home",
            scope="local",
            agents=("claude",),
            dry_run=True,
            **overrides,
        )
        code, out = _capture(lambda: run_setup(options))
        return int(code), str(out)  # type: ignore[call-overload]

    def init_out(self, **overrides: object) -> tuple[int, str]:
        options = InitOptions(
            target_dir=self.root, dry_run=True, home_dir=self.root / "home", **overrides
        )
        code, out = _capture(lambda: run_init(options))
        return int(code), str(out)  # type: ignore[call-overload]


class SetupNeverScansTests(_RepoCase):
    def test_setup_never_calls_the_repo_scan(self) -> None:
        self.write_toml(OFF_IO + PURE_CORE)
        boom = AssertionError("setup must not run the repo scan")
        # Every file the scan classifies goes through classify_source_path; setup must not reach it.
        with contextlib.ExitStack() as stack:
            for name in SCAN_FUNCTIONS:
                stack.enter_context(mock.patch(name, side_effect=boom))
            code, out = self.setup_out()
        self.assertEqual(code, 0)
        self.assertIn("Kept existing topdown.toml", out)

    def test_setup_drops_not_applied_and_points_to_init_dry_run(self) -> None:
        self.write_toml(PURE_CORE)
        _, out = self.setup_out()
        self.assertNotIn("Not applied", out)
        self.assertIn("topdown init --dry-run", out)


class CoverageTextTests(_RepoCase):
    def test_rule_off_reads_off_by_rules_in_setup_and_init(self) -> None:
        self.write_toml(OFF_IO + PURE_CORE)
        _, setup = self.setup_out()
        _, init = self.init_out()
        for out in (setup, init):
            self.assertIn("io-import: off by [rules] (CANON-02/io-import = off)", out)

    def test_one_line_says_how_to_turn_boundaries_on(self) -> None:
        self.write_toml("")
        for out in (self.setup_out()[1], self.init_out()[1]):
            self.assertEqual(out.count(STAY_OFF), 1)


class UnreadableConfigTests(_RepoCase):
    def test_broken_toml_says_cannot_be_read_and_shows_no_coverage(self) -> None:
        self.write_toml("[boundaries\npure_dirs = \n")
        for code, out in (self.setup_out(), self.init_out()):
            self.assertEqual(code, 0)
            self.assertIn("topdown.toml cannot be read", out)
            self.assertNotIn("Kept existing topdown.toml", out)
            self.assertNotIn("io-import", out)


class ProposalFilterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config_from_toml(PURE_CORE + OFF_IO, "/unused")[0]

    def not_applied(self, manifest: dict[str, object]) -> str:
        lines = config_status_lines(self.config, "exists (kept)", manifest)
        return " ".join(line for line in lines if "Not applied" in line)

    def test_candidate_already_in_kept_config_is_not_listed(self) -> None:
        text = self.not_applied({"boundaries": {"candidate_pure_dirs": ["core", "api"]}})
        self.assertNotIn("core", text)
        self.assertIn("api", text)

    def test_rule_level_already_set_in_kept_config_is_not_listed(self) -> None:
        proposed = {
            "CANON-02/io-import": {"level": "off"},
            "CANON-02/layer-import": {"level": "off"},
        }
        text = self.not_applied({"proposed_levels": proposed})
        self.assertNotIn("CANON-02/io-import", text)
        self.assertIn("CANON-02/layer-import", text)

    def test_order_listed_only_when_it_differs_from_kept_order(self) -> None:
        self.assertEqual(self.not_applied({"order": {"proposed": "callers-first"}}), "")
        self.assertIn("callees-first", self.not_applied({"order": {"proposed": "callees-first"}}))


class NewConfigCandidateTests(_RepoCase):
    def test_new_config_prints_candidates(self) -> None:
        _, out = self.init_out(yes=True)
        self.assertRegex(out, r"Candidates[^\n]*core")


class VerifyCommandTests(_RepoCase):
    def test_every_manager_uses_its_run_form(self) -> None:
        self.assertEqual(run_script_command("yarn", "check"), "yarn run check")
        self.assertEqual(run_script_command("bun", "test"), "bun run test")
        self.assertEqual(run_script_command("pnpm", "test"), "pnpm run test")
        self.assertEqual(run_script_command("npm", "test"), "npm run test")

    def test_yarn_project_never_emits_bare_yarn_script(self) -> None:
        (self.root / "package.json").write_text(
            '{"scripts": {"check": "tsc", "test": "vitest run"}}', encoding="utf-8"
        )
        (self.root / "yarn.lock").write_text("", encoding="utf-8")
        commands = discover_verify_commands(self.root)
        self.assertIn("yarn run check", commands)
        self.assertNotIn("yarn check", commands)
        self.assertNotIn("yarn test", commands)

    def test_broken_json_config_note_says_could_not_be_read_as_json(self) -> None:
        (self.root / "package.json").write_text("{bad", encoding="utf-8")
        (self.root / "deno.json").write_text("{bad", encoding="utf-8")
        notes = " ".join(discover_verify_notes(self.root))
        self.assertIn("package.json: could not be read as JSON", notes)
        self.assertIn("deno.json: could not be read as JSON", notes)
        self.assertNotIn("deno.json: not read (comments", notes)

    def test_deno_jsonc_note_mentions_comments(self) -> None:
        (self.root / "deno.jsonc").write_text('// note\n{"tasks": {}}\n', encoding="utf-8")
        notes = " ".join(discover_verify_notes(self.root))
        self.assertIn("deno.jsonc: not read (comments", notes)


class JsonStdoutTests(_RepoCase):
    def test_setup_json_stdout_is_only_json(self) -> None:
        self.write_toml(PURE_CORE)
        _, out = self.setup_out(as_json=True)
        self.assertIsInstance(json.loads(out), dict)

    def test_init_json_stdout_is_only_json(self) -> None:
        _, out = self.init_out(as_json=True)
        self.assertIsInstance(json.loads(out), dict)
