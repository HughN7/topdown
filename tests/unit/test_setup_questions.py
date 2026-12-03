"""Interactive setup's config questions: new config, existing config, refusals, no-ask modes."""

from __future__ import annotations

import contextlib
import io
import os
import stat
import tempfile
import tomllib
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from topdown.shell.init_toml import LOOP_NAME_QUESTION, TIER_TAG_QUESTION
from topdown.shell.setup_cmd import SetupOptions, run_setup

PURE = "Select pure_dirs"
SHELL = "Select shell_dirs"
EXHAUSTIVE = "Require every source dir"
ORDER = "Order direction for CANON-01/order"
SIX = (PURE, SHELL, EXHAUSTIVE, TIER_TAG_QUESTION, ORDER, LOOP_NAME_QUESTION)
SCAN_NAMES = (
    "topdown.shell.init_scan.scan_repo_layout",
    "topdown.shell.init_scan.scan_findings",
    "topdown.shell.init_scan.classify_source_path",
    "topdown.shell.init_cmd.scan_repo_layout",
)
COMMENTED = "# keep me\nexclude_dirs = []  # trailing\n\n[thresholds]\nmax_complexity = 15  # c\n"
INIT_PROPOSE = "topdown.shell.init_propose"


class Script:
    """Records every config question; answers with the offered default unless told otherwise."""

    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.asked: list[str] = []
        self.answers = answers or {}
        self.cancel_at: int | None = None

    def _answer(self, message: str, default: object) -> object:
        self.asked.append(message)
        if self.cancel_at is not None and len(self.asked) - 1 == self.cancel_at:
            return None
        for prefix, value in self.answers.items():
            if message.startswith(prefix):
                return value
        return default

    def confirm(self, message: str, *, default: bool = True) -> object:
        return self._answer(message, default)

    def select(self, message: str, choices: object, *, default: str | None = None) -> object:
        return self._answer(message, default)

    def checkbox(self, message: str, choices: object, *, defaults: tuple[str, ...] = ()) -> object:
        return self._answer(message, defaults)

    def kinds(self) -> list[str]:
        return [next((name for name in SIX if text.startswith(name)), text) for text in self.asked]


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "repo"
        for name in ("core", "adapters", "docs"):
            (self.root / name).mkdir(parents=True)
        self.toml = self.root / "topdown.toml"

    def tearDown(self) -> None:
        for path in (self.toml,):
            if path.exists():
                path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        self._tmp.cleanup()

    def run_setup(self, script: Script, **overrides: object) -> tuple[int, str]:
        options = SetupOptions(
            target_dir=self.root, home_dir=Path(self._tmp.name) / "home", **overrides
        )
        patches = [mock.patch(name, side_effect=AssertionError("scan")) for name in SCAN_NAMES]
        buf = io.StringIO()
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(
                mock.patch("topdown.shell.setup_cmd.is_interactive_tty", lambda: True)
            )
            stack.enter_context(
                mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=("claude",))
            )
            stack.enter_context(
                mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local")
            )
            stack.enter_context(
                mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True)
            )
            stack.enter_context(mock.patch(f"{INIT_PROPOSE}.ask_confirm", script.confirm))
            stack.enter_context(mock.patch(f"{INIT_PROPOSE}.ask_select", script.select))
            stack.enter_context(mock.patch(f"{INIT_PROPOSE}.ask_checkbox", script.checkbox))
            stack.enter_context(contextlib.redirect_stdout(buf))
            code = run_setup(options)
        return code, buf.getvalue()

    def written(self) -> dict[str, object]:
        return tomllib.loads(self.toml.read_text(encoding="utf-8"))


class NewConfigTests(_Case):
    def test_questions_come_in_the_agreed_order_with_directory_hints(self) -> None:
        script = Script()
        code, _ = self.run_setup(script)
        self.assertEqual(code, 0)
        self.assertEqual(script.kinds(), list(SIX))

    def test_defaults_are_recorded_for_a_new_config(self) -> None:
        self.run_setup(Script())
        data = self.written()
        self.assertEqual(data["boundaries"]["pure_dirs"], ["core"])  # type: ignore[index]
        self.assertEqual(data["boundaries"]["shell_dirs"], ["adapters"])  # type: ignore[index]
        self.assertIs(data["boundaries"]["exhaustive_dirs"], True)  # type: ignore[index]
        self.assertEqual(data["order"], "callers-first")
        self.assertIs(data["thresholds"]["require_tier_tags"], False)  # type: ignore[index]
        self.assertIs(data["thresholds"]["allow_loop_index_names"], True)  # type: ignore[index]

    def test_exhaustive_is_asked_only_when_a_directory_was_chosen(self) -> None:
        script = Script({PURE: (), SHELL: ()})
        self.run_setup(script)
        self.assertEqual(
            script.kinds(), [PURE, SHELL, TIER_TAG_QUESTION, ORDER, LOOP_NAME_QUESTION]
        )
        self.assertNotIn("boundaries", self.written())

    def test_chosen_answers_are_written(self) -> None:
        script = Script(
            {PURE: ("core",), SHELL: (), ORDER: "callees-first", TIER_TAG_QUESTION: True}
        )
        self.run_setup(script)
        data = self.written()
        self.assertEqual(data["order"], "callees-first")
        self.assertEqual(data["boundaries"]["pure_dirs"], ["core"])  # type: ignore[index]
        self.assertIs(data["thresholds"]["require_tier_tags"], True)  # type: ignore[index]

    def test_cancel_at_any_question_writes_nothing(self) -> None:
        for index in range(len(SIX)):
            with self.subTest(question=index):
                script = Script()
                script.cancel_at = index
                code, out = self.run_setup(script)
                self.assertEqual(code, 0)
                self.assertIn("cancelled", out.lower())
                self.assertFalse(self.toml.exists())
                self.assertFalse((self.root / ".claude").exists())

    def test_after_a_change_the_approval_line_says_hooks_wait_for_approval(self) -> None:
        _, out = self.run_setup(Script())
        self.assertIn("Changed topdown.toml", out)
        self.assertIn("Approval:", out)
        self.assertFalse((self.root / ".topdown").exists())


class DirHintTests(_Case):
    def test_hints_come_from_directory_names_without_reading_files(self) -> None:
        from topdown.shell.setup_config import dir_hints

        for name in ("src/domain", "src/adapters", "node_modules/x", ".git", "build"):
            (self.root / name).mkdir(parents=True)
        hints = dir_hints(self.root)
        self.assertEqual(
            hints.source_dirs, ("adapters", "core", "docs", "src/adapters", "src/domain")
        )
        self.assertEqual(hints.candidate_pure_dirs, ("core", "src/domain"))
        self.assertEqual(hints.candidate_shell_dirs, ("adapters", "src/adapters"))


class ExistingConfigTests(_Case):
    def test_all_enter_leaves_the_file_byte_identical(self) -> None:
        self.toml.write_text(COMMENTED, encoding="utf-8")
        before = self.toml.read_bytes()
        script = Script()
        code, _ = self.run_setup(script)
        self.assertEqual(code, 0)
        self.assertEqual(self.toml.read_bytes(), before)
        self.assertEqual(script.kinds(), [name for name in SIX if name != EXHAUSTIVE])

    def test_only_keys_the_file_does_not_set_are_asked(self) -> None:
        self.toml.write_text(
            'order = "callers-first"\n[boundaries]\npure_dirs = ["core"]\nshell_dirs = []\n'
            "[thresholds]\nrequire_tier_tags = true\n",
            encoding="utf-8",
        )
        script = Script()
        self.run_setup(script)
        self.assertEqual(script.kinds(), [LOOP_NAME_QUESTION])

    def test_changed_answers_touch_only_their_own_lines_and_keep_comments(self) -> None:
        self.toml.write_text(COMMENTED, encoding="utf-8")
        script = Script(
            {PURE: ("core",), SHELL: (), ORDER: "callees-first", TIER_TAG_QUESTION: True}
        )
        self.run_setup(script)
        before = COMMENTED.splitlines()
        after = [
            line for line in self.toml.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        before = [line for line in before if line.strip()]
        self.assertEqual([line for line in after if line in before], before)
        added = [line for line in after if line not in before and line.strip()]
        self.assertCountEqual(
            added,
            [
                'order = "callees-first"',
                "[boundaries]",
                'pure_dirs = ["core"]',
                "exhaustive_dirs = true",
                "require_tier_tags = true",
            ],
        )
        self.assertIn("# keep me", after)
        self.assertIn("max_complexity = 15  # c", after)

    def test_the_order_question_offers_callers_first_as_the_default(self) -> None:
        self.toml.write_text(COMMENTED, encoding="utf-8")
        seen: dict[str, object] = {}

        class Spy(Script):
            def select(self, message, choices, *, default=None):  # type: ignore[no-untyped-def]
                seen["default"] = default
                return super().select(message, choices, default=default)

        self.run_setup(Spy())
        self.assertEqual(seen["default"], "callers-first")


class RefusalTests(_Case):
    def _unsafe(self) -> dict[str, Callable[[], None]]:
        write = self.toml.write_bytes
        return {
            "crlf": lambda: write(b"[thresholds]\r\nmax_complexity = 15\r\n"),
            "bom": lambda: write(b"\xef\xbb\xbf[thresholds]\nmax_complexity = 15\n"),
            "inline": lambda: write(b"thresholds = { max_complexity = 15 }\n"),
            "dotted": lambda: write(b'boundaries.pure_dirs = ["core"]\n'),
            "duplicate": lambda: write(b"[thresholds]\n[thresholds]\n"),
            "binary": lambda: write(b"\xff\xfe = 1\n"),
            "readonly": lambda: (
                write(b"[thresholds]\nmax_complexity = 15\n"),
                os.chmod(self.toml, stat.S_IRUSR),
            ),
        }

    def test_unsafe_shapes_are_refused_with_one_line_and_no_write(self) -> None:
        for name, make in self._unsafe().items():
            with self.subTest(shape=name):
                if self.toml.exists():
                    self.toml.chmod(stat.S_IRUSR | stat.S_IWUSR)
                make()
                before = self.toml.read_bytes()
                script = Script()
                code, out = self.run_setup(script)
                self.assertEqual(code, 0)
                self.assertEqual(script.asked, [])
                self.assertEqual(self.toml.read_bytes(), before)
                refusals = [line for line in out.splitlines() if "cannot be edited" in line]
                self.assertEqual(len(refusals), 1, out)


class BackstopTests(_Case):
    def test_edits_for_a_file_that_turned_unsafe_abort_before_any_write(self) -> None:
        from topdown.shell.setup_cmd import execute_setup

        self.toml.write_bytes(b"[thresholds]\r\nmax_complexity = 15\r\n")
        options = SetupOptions(
            target_dir=self.root,
            home_dir=Path(self._tmp.name) / "home",
            scope="local",
            agents=("claude",),
            config_edits=(("order", "callees-first"),),
        )
        manifest, error = execute_setup(options)
        self.assertIsNone(manifest)
        self.assertIn("cannot be edited", error or "")
        self.assertFalse((self.root / ".claude").exists())


class NoQuestionTests(_Case):
    def test_modes_that_answer_for_you_ask_nothing_and_write_no_config(self) -> None:
        cases = (
            {"yes": True},
            {"agents": ("claude",), "scope": "local"},
            {"as_json": True},
            {"dry_run": True},
        )
        for overrides in cases:
            with self.subTest(**overrides):
                script = Script()
                self.run_setup(script, **overrides)
                self.assertEqual(script.asked, [])
                self.assertFalse(self.toml.exists())

    def test_without_a_terminal_nothing_is_asked(self) -> None:
        script = Script()
        options = SetupOptions(target_dir=self.root, home_dir=Path(self._tmp.name) / "home")
        with (
            mock.patch("topdown.shell.setup_cmd.is_interactive_tty", return_value=False),
            mock.patch(f"{INIT_PROPOSE}.ask_confirm", script.confirm),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            run_setup(options)
        self.assertEqual(script.asked, [])
        self.assertFalse(self.toml.exists())


class SharedWordingTests(_Case):
    def test_init_and_setup_ask_the_same_questions_with_the_same_wording(self) -> None:
        from topdown.shell.init_propose import propose_settings
        from topdown.shell.init_scan import scan_repo_layout
        from topdown.shell.init_toml import StarterSettings

        for name in ("core", "adapters"):
            (self.root / name / "mod.py").write_text("x = 1\n", encoding="utf-8")
        setup_script = Script()
        self.run_setup(setup_script)
        init_script = Script()
        scan = scan_repo_layout(self.root)
        self.toml.unlink()
        with (
            mock.patch(f"{INIT_PROPOSE}.ask_confirm", init_script.confirm),
            mock.patch(f"{INIT_PROPOSE}.ask_select", init_script.select),
            mock.patch(f"{INIT_PROPOSE}.ask_checkbox", init_script.checkbox),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            propose_settings(scan, StarterSettings(), force=False)
        shared = [text for text in init_script.asked if text.startswith(tuple(SIX))]
        self.assertEqual(len(shared), len(SIX))
        for index, (from_init, from_setup) in enumerate(zip(shared, setup_script.asked)):
            if index != SIX.index(ORDER):
                self.assertEqual(from_init, from_setup)
        self.assertTrue(shared[SIX.index(ORDER)].startswith(ORDER))


if __name__ == "__main__":
    unittest.main()
