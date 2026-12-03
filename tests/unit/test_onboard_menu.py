"""The end-of-onboarding offer: one default-No question that opens the settings menu on Yes."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from topdown.shell import init_cmd
from topdown.shell.init_cmd import InitOptions, finish_interactive_setup, run_init
from topdown.shell.setup_cmd import SetupOptions, run_resolved_options, run_setup, run_uninstall

QUESTION = "Change any other setting now?"
SETUP = "topdown.shell.setup_cmd"
ONBOARD = "topdown.shell.onboard_menu"
STARTER = b"[thresholds]\nmax_complexity = 15\n"


class OnboardOfferTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "repo"
        self.root.mkdir()
        self.home = base / "home"
        self.home.mkdir()
        self.toml = self.root / "topdown.toml"
        self.toml.write_bytes(STARTER)
        self.chosen = SetupOptions(
            target_dir=self.root,
            home_dir=self.home,
            scope="local",
            agents=("generic",),
            install_hooks=False,
            install_skills=True,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _interactive_setup(
        self, answer: object, **flags: object
    ) -> tuple[int, mock.Mock, mock.Mock]:
        """Run setup as a terminal would: walkthrough mocked, offer answered with `answer`."""
        asked = SetupOptions(target_dir=self.root, home_dir=self.home)
        with (
            mock.patch(f"{SETUP}.is_interactive_tty", return_value=True),
            mock.patch(f"{ONBOARD}.is_interactive_tty", return_value=True),
            mock.patch(
                "topdown.shell.setup_cmd.prompt_interactive_setup", return_value=self.chosen
            ),
            mock.patch(f"{ONBOARD}.ask_confirm", return_value=answer) as ask,
            mock.patch(f"{ONBOARD}.run_editor", return_value=0) as editor,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = run_setup(replace_flags(asked, flags))
        return code, ask, editor

    def test_asked_once_after_interactive_setup_with_default_no(self) -> None:
        code, ask, editor = self._interactive_setup(False)
        self.assertEqual(code, 0)
        ask.assert_called_once_with(QUESTION, default=False)
        editor.assert_not_called()

    def test_enter_n_eof_and_ctrl_c_write_nothing_more(self) -> None:
        for answer in (False, None):
            with self.subTest(answer=answer):
                before = self.toml.read_bytes()
                code, _, editor = self._interactive_setup(answer)
                self.assertEqual(code, 0)
                editor.assert_not_called()
                self.assertEqual(self.toml.read_bytes(), before)

    def test_yes_opens_the_same_menu_on_this_repo_config(self) -> None:
        code, _, editor = self._interactive_setup(True)
        self.assertEqual(code, 0)
        editor.assert_called_once_with(self.toml)

    def test_menu_exit_code_does_not_change_setup_exit_code(self) -> None:
        asked = SetupOptions(target_dir=self.root, home_dir=self.home)
        with (
            mock.patch(f"{SETUP}.is_interactive_tty", return_value=True),
            mock.patch(f"{ONBOARD}.is_interactive_tty", return_value=True),
            mock.patch(
                "topdown.shell.setup_cmd.prompt_interactive_setup", return_value=self.chosen
            ),
            mock.patch(f"{ONBOARD}.ask_confirm", return_value=True),
            mock.patch(f"{ONBOARD}.run_editor", return_value=130),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(run_setup(asked), 0)

    def test_never_asked_with_yes_json_or_dry_run(self) -> None:
        for flags in ({"yes": True}, {"as_json": True}, {"dry_run": True}):
            with self.subTest(flags=flags):
                _, ask, editor = self._interactive_setup(True, **flags)
                ask.assert_not_called()
                editor.assert_not_called()

    def test_never_asked_without_a_terminal(self) -> None:
        asked = SetupOptions(target_dir=self.root, home_dir=self.home, scope="local")
        with (
            mock.patch(f"{SETUP}.is_interactive_tty", return_value=False),
            mock.patch(f"{ONBOARD}.is_interactive_tty", return_value=False),
            mock.patch(f"{ONBOARD}.ask_confirm", return_value=True) as ask,
            mock.patch(f"{ONBOARD}.run_editor", return_value=0) as editor,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            run_setup(asked)
        ask.assert_not_called()
        editor.assert_not_called()

    def test_never_asked_when_flags_answer_the_questions(self) -> None:
        asked = SetupOptions(target_dir=self.root, home_dir=self.home, agents=("generic",))
        with (
            mock.patch(f"{SETUP}.is_interactive_tty", return_value=True),
            mock.patch(f"{ONBOARD}.is_interactive_tty", return_value=True),
            mock.patch(f"{ONBOARD}.ask_confirm", return_value=True) as ask,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            run_setup(asked)
        ask.assert_not_called()

    def test_config_lock_skips_the_question(self) -> None:
        with mock.patch.dict(os.environ, {"TOPDOWN_LOCK_CONFIGS": "1"}):
            _, ask, editor = self._interactive_setup(True)
        ask.assert_not_called()
        editor.assert_not_called()

    def test_uninstall_never_asked(self) -> None:
        with (
            mock.patch(f"{SETUP}.is_interactive_tty", return_value=True),
            mock.patch(f"{ONBOARD}.is_interactive_tty", return_value=True),
            mock.patch(f"{SETUP}.prompt_interactive_uninstall", return_value=None),
            mock.patch(f"{ONBOARD}.ask_confirm", return_value=True) as ask,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            run_uninstall(SetupOptions(target_dir=self.root, home_dir=self.home))
        ask.assert_not_called()

    def test_cancelled_walkthrough_is_not_offered(self) -> None:
        with (
            mock.patch(f"{SETUP}.is_interactive_tty", return_value=True),
            mock.patch(f"{ONBOARD}.is_interactive_tty", return_value=True),
            mock.patch(f"{SETUP}.prompt_interactive_setup", return_value=None),
            mock.patch(f"{ONBOARD}.ask_confirm", return_value=True) as ask,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = run_resolved_options(SetupOptions(target_dir=self.root, home_dir=self.home))
        self.assertEqual(code, 0)
        ask.assert_not_called()

    def test_offer_writes_no_trust_or_approval_file(self) -> None:
        self._interactive_setup(True)
        self.assertFalse((self.root / ".topdown").exists())


class OnboardOfferInitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.toml = self.root / "topdown.toml"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _init(self, outcome: tuple[int, bool, bool], **flags: object) -> tuple[int, mock.Mock]:
        options = InitOptions(target_dir=self.root, interactive=True, **flags)
        with (
            mock.patch.object(init_cmd, "validate_init_options", return_value=None),
            mock.patch.object(init_cmd, "run_init_interactive_mode", return_value=outcome),
            mock.patch.object(init_cmd, "_finish_init", side_effect=lambda code, *_: code),
            mock.patch(f"{ONBOARD}.offer_settings_menu") as offer,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = run_init(options)
        return code, offer

    def test_finished_walkthrough_offers_the_menu(self) -> None:
        code, offer = self._init((0, True, True))
        self.assertEqual(code, 0)
        offer.assert_called_once_with(self.root.resolve())

    def test_cancelled_walkthrough_is_not_offered(self) -> None:
        _, offer = self._init((0, True, False))
        offer.assert_not_called()

    def test_failed_init_is_not_offered(self) -> None:
        code, offer = self._init((2, True, True))
        self.assertEqual(code, 2)
        offer.assert_not_called()

    def test_dry_run_and_json_are_not_offered(self) -> None:
        for flags in ({"dry_run": True}, {"as_json": True}):
            with self.subTest(flags=flags):
                _, offer = self._init((0, False, True), **flags)
                offer.assert_not_called()

    def test_finished_harness_step_counts_as_finished(self) -> None:
        plan = mock.Mock()
        with (
            mock.patch.object(init_cmd, "ask_confirm", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(finish_interactive_setup(plan, ()), (0, True))

    def test_ctrl_c_at_harness_question_is_a_cancel(self) -> None:
        plan = mock.Mock()
        with (
            mock.patch.object(init_cmd, "ask_confirm", return_value=None),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(finish_interactive_setup(plan, ()), (0, False))


def replace_flags(options: SetupOptions, flags: dict[str, object]) -> SetupOptions:
    """The asked options with the given flag overrides (yes, as_json, dry_run)."""
    return replace(options, **flags)


if __name__ == "__main__":
    unittest.main()
