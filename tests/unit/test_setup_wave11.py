"""Wave 11 item 5: init summary, interactive prompts, --yes order, flag and rule-pack messages."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from topdown.shell.check_options import CheckOptions, check_mode_error, validate_options
from topdown.shell.discovery import SKIP_DIRS
from topdown.shell.init_cmd import InitOptions, run_init
from topdown.shell.init_scan import scan_repo_layout
from topdown.shell.init_toml import StarterSettings, build_starter_toml

INIT_PROPOSE = "topdown.shell.init_propose"


def _run_init_text(root: Path, **overrides: object) -> str:
    home = root / "home"
    options = InitOptions(target_dir=root, dry_run=True, home_dir=home, **overrides)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        run_init(options)
    return buf.getvalue()


class InitSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_summary_lists_kept_and_unapplied_proposals(self) -> None:
        (self.root / "core").mkdir()
        (self.root / "core" / "model.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "topdown.toml").write_text("# existing\n", encoding="utf-8")
        out = _run_init_text(self.root)
        self.assertIn("Kept existing topdown.toml", out)
        self.assertIn("Not applied", out)

    def test_boundary_summary_shows_off_categories(self) -> None:
        out = _run_init_text(self.root)
        self.assertIn("Boundaries", out)
        self.assertIn("layer-import: inactive (needs layers)", out)
        self.assertIn("forbid: inactive (needs [[boundaries.forbid]])", out)

    def test_fixed_skips_listed(self) -> None:
        out = _run_init_text(self.root)
        self.assertIn("Always skipped", out)
        for name in (".claude", "node_modules", ".git"):
            self.assertIn(name, out)
        self.assertTrue(set(SKIP_DIRS) >= {".claude", "node_modules"})

    def test_yes_keeps_callers_first_and_prints_style(self) -> None:
        out = _run_init_text(self.root, yes=True)
        self.assertIn('order = "callers-first"', out)
        self.assertRegex(out, r"Order direction: detected (callers-first|callees-first)")

    def test_gitignore_still_not_honoured_by_scan(self) -> None:
        (self.root / ".gitignore").write_text("hidden/\n", encoding="utf-8")
        (self.root / "hidden").mkdir()
        (self.root / "hidden" / "mod.py").write_text("x = 1\n", encoding="utf-8")
        self.assertIn("hidden", scan_repo_layout(self.root).source_dirs)


class CandidatesLineTests(unittest.TestCase):
    def test_candidates_line_absent_when_none(self) -> None:
        text = build_starter_toml(StarterSettings())
        self.assertNotIn("candidates detected", text)

    def test_candidates_line_present_when_some(self) -> None:
        settings = replace(StarterSettings(), candidate_pure_dirs=("core",))
        self.assertIn("candidates detected", build_starter_toml(settings))


class InteractivePromptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "core").mkdir()
        (self.root / "core" / "model.py").write_text("x = 1\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_agent_folder_exclusion_offered_only_interactively_never_with_yes(self) -> None:
        (self.root / ".agents").mkdir()
        (self.root / ".agents" / "tool.py").write_text("x = 1\n", encoding="utf-8")
        from topdown.shell.init_propose import propose_settings

        scan = scan_repo_layout(self.root)
        asked: list[str] = []

        def record(message: str, choices: object = (), **kwargs: object) -> tuple[str, ...]:
            asked.append(message)
            return ()

        with (
            mock.patch(f"{INIT_PROPOSE}.ask_checkbox", side_effect=record),
            mock.patch(f"{INIT_PROPOSE}.ask_select", return_value="callers-first"),
            mock.patch(f"{INIT_PROPOSE}.ask_confirm", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            propose_settings(scan, StarterSettings(), force=False)
        self.assertTrue(any("agent folder" in message.lower() for message in asked))

        with mock.patch(f"{INIT_PROPOSE}.ask_checkbox", side_effect=AssertionError("asked")):
            out = _run_init_text(self.root, yes=True)
        self.assertIn("topdown.toml", out)

    def test_no_pure_or_shell_selected_says_boundaries_stay_off(self) -> None:
        from topdown.shell.init_propose import propose_settings

        scan = scan_repo_layout(self.root)
        buf = io.StringIO()
        with (
            mock.patch(f"{INIT_PROPOSE}.ask_checkbox", return_value=()),
            mock.patch(f"{INIT_PROPOSE}.ask_select", return_value="callers-first"),
            mock.patch(f"{INIT_PROPOSE}.ask_confirm", return_value=False),
            contextlib.redirect_stdout(buf),
        ):
            propose_settings(scan, StarterSettings(), force=False)
        self.assertIn("boundaries stay off", buf.getvalue())


class CheckModeErrorTests(unittest.TestCase):
    def test_xray_plus_receipt_error_names_both_flags(self) -> None:
        options = CheckOptions(paths=(".",), xray=True, receipt=True)
        message = check_mode_error(options)
        self.assertIsNotNone(message)
        assert message is not None
        self.assertIn("--xray and --receipt", message)
        self.assertIn("one mode", message)
        self.assertEqual(validate_options(options), message)

    def test_single_mode_has_no_error(self) -> None:
        self.assertIsNone(check_mode_error(CheckOptions(paths=(".",), xray=True)))


class RulesCorePointerTests(unittest.TestCase):
    def test_rules_core_points_to_rules_list(self) -> None:
        from topdown.shell.cli_commands import rules_pack_pointer

        message = rules_pack_pointer(["core"])
        self.assertIsNotNone(message)
        assert message is not None
        self.assertIn("topdown rules --list", message)
        self.assertIsNone(rules_pack_pointer(["core/base"]))


BUN_TOML = "[boundaries]\npure_dirs = []\nshell_dirs = []\n"
CATEGORIES = ("io-import", "shell-import", "unmapped-dir", "layer-import", "forbid")


def _write_bun_fixture(root: Path) -> None:
    (root / "package.json").write_text(
        '{"name": "fixture", "packageManager": "bun@1.2.0", '
        '"scripts": {"test": "bun test", "typecheck": "tsc --noEmit"}}\n',
        encoding="utf-8",
    )
    (root / "bun.lock").write_text("{}\n", encoding="utf-8")
    (root / "src" / "core").mkdir(parents=True)
    (root / "src" / "shell").mkdir(parents=True)
    (root / "src" / "core" / "model.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (root / "src" / "shell" / "io.ts").write_text("export const y = 2;\n", encoding="utf-8")


def _setup_text(root: Path, **overrides: object) -> str:
    from topdown.shell.setup_cmd import SetupOptions, run_setup

    options = SetupOptions(
        target_dir=root,
        home_dir=root / "home",
        scope="local",
        agents=("claude",),
        dry_run=True,
        **overrides,
    )
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        run_setup(options)
    return buf.getvalue()


class SetupSummaryTests(unittest.TestCase):
    """Item 1: `topdown setup` prints the same boundary block as `topdown init`."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write_bun_fixture(self.root)
        (self.root / "topdown.toml").write_text(BUN_TOML, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_setup_prints_every_category_with_kept_toml(self) -> None:
        out = _setup_text(self.root)
        for category in CATEGORIES:
            self.assertRegex(out, rf"{category}: (off by \[rules\]|inactive)")
        self.assertIn("Kept existing topdown.toml", out)
        self.assertNotIn("Not applied", out)
        self.assertIn("topdown init --dry-run", out)

    def test_setup_boundary_lines_are_the_init_lines(self) -> None:
        from topdown.core.boundary_coverage import coverage_lines
        from topdown.core.config import load_config_from_toml

        config = load_config_from_toml(BUN_TOML, self.root.as_posix())[0]
        expected = coverage_lines(config)
        setup_out = _setup_text(self.root)
        init_out = _run_init_text(self.root)
        for line in expected:
            self.assertIn(line, setup_out)
            self.assertIn(line, init_out)

    def test_setup_without_toml_says_how_to_create_one(self) -> None:
        (self.root / "topdown.toml").unlink()
        out = _setup_text(self.root)
        self.assertIn("No topdown.toml", out)
        self.assertNotIn("Kept existing topdown.toml", out)

    def test_interactive_setup_prints_same_block(self) -> None:
        from topdown.shell.setup_cmd import SetupOptions, run_setup

        asked = SetupOptions(target_dir=self.root, home_dir=self.root / "home")
        chosen = replace(asked, scope="local", agents=("claude",), dry_run=True)
        buf = io.StringIO()
        with (
            mock.patch("topdown.shell.setup_cmd.is_interactive_tty", return_value=True),
            mock.patch("topdown.shell.setup_cmd.prompt_interactive_setup", return_value=chosen),
            contextlib.redirect_stdout(buf),
        ):
            code = run_setup(asked)
        self.assertEqual(code, 0)
        self.assertIn("Kept existing topdown.toml", buf.getvalue())
        self.assertIn("io-import: inactive", buf.getvalue())

    def test_setup_yes_and_json_paths(self) -> None:
        self.assertIn("Boundaries:", _setup_text(self.root, yes=True))
        buf = io.StringIO()
        from topdown.shell.setup_cmd import SetupOptions, run_setup

        opts = SetupOptions(
            target_dir=self.root,
            home_dir=self.root / "home",
            scope="local",
            agents=("claude",),
            dry_run=True,
            as_json=True,
        )
        with contextlib.redirect_stdout(buf):
            run_setup(opts)
        self.assertNotIn("Boundaries:", buf.getvalue())


class DenoAndVerifyNoteTests(unittest.TestCase):
    """Item 4 and item 5 (lockfile notes): the summary says what was not read."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_deno_jsonc_with_comments_says_tasks_not_read(self) -> None:
        (self.root / "deno.jsonc").write_text(
            '{\n  // comment\n  "tasks": {"test": "deno test"}\n}\n', encoding="utf-8"
        )
        out = _run_init_text(self.root, yes=True)
        self.assertIn("deno.jsonc: not read", out)
        self.assertNotIn("deno task", out)

    def test_several_lockfiles_named_in_summary(self) -> None:
        _write_bun_fixture(self.root)
        (self.root / "package-lock.json").write_text("{}\n", encoding="utf-8")
        out = _run_init_text(self.root, yes=True)
        self.assertIn("several lockfiles", out)

    def test_plain_deno_json_adds_no_note(self) -> None:
        (self.root / "deno.json").write_text('{"tasks": {"test": "deno test"}}\n', encoding="utf-8")
        self.assertNotIn("its tasks were not read", _run_init_text(self.root, yes=True))


class OrderWordingTests(unittest.TestCase):
    """Item 5: the detected style is never called proposed when it is not applied."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "core").mkdir()
        # Ten call edges, all callee-above: enough for the detector to say callees-first.
        bodies = (
            "def f0() -> int:\n    return 0\n",
            "def f1() -> int:\n    return f0()\n",
            "def f2() -> int:\n    return f0() + f1()\n",
            "def f3() -> int:\n    return f0() + f1() + f2()\n",
            "def f4() -> int:\n    return f0() + f1() + f2() + f3()\n",
        )
        (self.root / "core" / "model.py").write_text("\n\n".join(bodies), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_yes_says_detected_kept_and_how_to_adopt(self) -> None:
        out = _run_init_text(self.root, yes=True)
        self.assertIn("Order direction: detected callees-first", out)
        self.assertIn("kept callers-first", out)
        self.assertIn('to adopt it set order = "callees-first"', out)
        self.assertNotIn("proposed", out)


class AgentFolderCandidateTests(unittest.TestCase):
    """Item 2: only folders not already skipped are offered; each line says it stops checking."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "core").mkdir()
        (self.root / "core" / "model.py").write_text("x = 1\n", encoding="utf-8")
        for name in (".superpowers", ".claude", ".codex", ".cursor"):
            (self.root / name).mkdir()
            (self.root / name / "tool.py").write_text("x = 1\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_superpowers_offered_unselected_and_says_it_stops_checking(self) -> None:
        from topdown.shell.init_propose import propose_settings

        scan = scan_repo_layout(self.root)
        seen: dict[str, object] = {}

        def record(message: str, choices: tuple[tuple[str, str], ...] = (), **kwargs: object):
            if "agent folder" in message.lower():
                seen["choices"] = choices
                seen["defaults"] = kwargs.get("defaults")
            return ()

        with (
            mock.patch(f"{INIT_PROPOSE}.ask_checkbox", side_effect=record),
            mock.patch(f"{INIT_PROPOSE}.ask_select", return_value="callers-first"),
            mock.patch(f"{INIT_PROPOSE}.ask_confirm", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            propose_settings(scan, StarterSettings(), force=False)
        labels = dict(seen["choices"])  # type: ignore[arg-type]
        self.assertEqual(sorted(labels), [".superpowers"])
        self.assertIn(
            "stops checking this folder in topdown check; hooks and Stop keep checking",
            labels[".superpowers"],
        )
        self.assertIn("until a human approves this config", labels[".superpowers"])
        self.assertEqual(seen["defaults"], ())


class ModeHelpTests(unittest.TestCase):
    """Item 3: every mode flag's help says only one mode per run."""

    def test_each_mode_flag_help_says_one_mode_per_run(self) -> None:
        import typer.main

        from topdown.shell.cli import app

        check_command = typer.main.get_command(app).commands["check"]
        helps = {
            param.opts[0]: param.help or ""
            for param in check_command.params
            if param.opts and param.opts[0] in MODE_FLAGS
        }
        self.assertEqual(sorted(helps), sorted(MODE_FLAGS))
        for flag in MODE_FLAGS:
            self.assertIn("Only one mode per run.", helps[flag], msg=flag)


MODE_FLAGS = ("--outline", "--xray", "--receipt", "--refactor-plan", "--write-baseline")


if __name__ == "__main__":
    unittest.main()
