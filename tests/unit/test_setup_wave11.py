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
        self.assertRegex(out, r"layer-import\s+off")
        self.assertRegex(out, r"forbid\s+off")

    def test_fixed_skips_listed(self) -> None:
        out = _run_init_text(self.root)
        self.assertIn("Always skipped", out)
        for name in (".claude", "node_modules", ".git"):
            self.assertIn(name, out)
        self.assertTrue(set(SKIP_DIRS) >= {".claude", "node_modules"})

    def test_yes_keeps_callers_first_and_prints_style(self) -> None:
        out = _run_init_text(self.root, yes=True)
        self.assertIn('order = "callers-first"', out)
        self.assertRegex(out, r"Order direction: proposed (callers-first|callees-first)")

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


if __name__ == "__main__":
    unittest.main()
