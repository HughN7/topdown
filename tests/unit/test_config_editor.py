"""The settings menu and the extended `topdown config set`: one table, one guarded write path."""

from __future__ import annotations

import io
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from topdown.core.config import load_config_from_toml
from topdown.core.config_settings import (
    SETTINGS,
    SETTINGS_BY_KEY,
    mutate_config,
    parse_value,
    source_of,
    value_in,
)
from topdown.shell import cli_commands, config_editor
from topdown.shell.cli_commands import _bare_config_path
from topdown.shell.config_cmd import run_config
from topdown.shell.config_editor import run_editor
from topdown.shell.pre_tool_guard import guarded_action

REPO = Path(__file__).resolve().parents[2]
SAMPLE = {
    "bool": ("true", True),
    "int": ("7", 7),
    "list": ("a, b/c", ["a", "b/c"]),
}
START = (
    b"# keep this comment\r\n[thresholds]\r\nmax_complexity = 9  # why\r\n\r\n"
    b"[hook]\r\nlog = true\r\n"
)


def scripted(*answers: object) -> tuple[Callable[[str], str], list[str]]:
    """An `ask` that returns each answer in turn (an exception class is raised instead)."""
    prompts: list[str] = []
    queue = list(answers)

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        if not queue:
            raise EOFError
        answer = queue.pop(0)
        if isinstance(answer, type) and issubclass(answer, BaseException):
            raise answer
        return str(answer)

    return ask, prompts


class EditorCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.toml = self.root / "topdown.toml"
        self.toml.write_bytes(START)
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TOPDOWN_LOCK_CONFIGS", None)

    def edit(self, *answers: object) -> tuple[int, list[str], list[str]]:
        ask, prompts = scripted(*answers)
        lines: list[str] = []
        code = run_editor(None, ask=ask, say=lines.append)
        return code, lines, prompts

    def number_of(self, key: str) -> str:
        lines: list[str] = []
        run_editor(None, ask=scripted("q")[0], say=lines.append)
        row = next(line for line in lines if f". {key} = " in line)
        return row.split(".")[0].strip()


class SettableKeyTests(unittest.TestCase):
    def test_every_settable_key_round_trips(self) -> None:
        for setting in SETTINGS:
            if setting.view_only:
                continue
            with self.subTest(key=setting.key):
                if setting.kind == "choice":
                    text, expected = setting.choices[-1], setting.choices[-1]
                else:
                    text, expected = SAMPLE[setting.kind]
                base = "# top\n[boundaries]\nlayers = []  # keep\n"
                updated, error = mutate_config(base, action="set", key=setting.key, value=text)
                self.assertIsNone(error, error)
                self.assertIn("# top", updated)
                self.assertIn("layers = []  # keep", updated)
                config, load_error = load_config_from_toml(updated, "")
                self.assertIsNone(load_error)
                self.assertEqual(value_in(config, setting), expected)

    def test_config_set_covers_missing_keys_with_shared_validation(self) -> None:
        for key in ("exclude_dirs", "order", "hook.block_on", "hook.budget_ms", "hook.log"):
            self.assertIn(key, SETTINGS_BY_KEY)
        bad = {
            "max_complexity": "abc",
            "max_function_lines": "-3",
            "hook.budget_ms": "0",
            "hook.block_on": "sometimes",
            "hook.log": "maybe",
            "order": "sideways",
            "complexity_mode": "loud",
            "exhaustive_dirs": "yes",
        }
        for key, text in bad.items():
            with self.subTest(key=key):
                updated, error = mutate_config(
                    "[hook]\nlog = true\n", action="set", key=key, value=text
                )
                self.assertIsNone(updated)
                self.assertIn(key, error)
                self.assertIsNone(parse_value(SETTINGS_BY_KEY[key], text)[0])

    def test_set_of_missing_keys_through_the_command_keeps_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "topdown.toml"
            path.write_text('# hi\norder = "callees-first"  # why\n[hook]\nlog = true # x\n')
            for key, value in (
                ("hook.budget_ms", "900"),
                ("exclude_dirs", "a,b"),
                ("order", "callers-first"),
            ):
                self.assertEqual(run_config("set", key, value, config_path=path), 0)
            text = path.read_text()
            self.assertIn("# hi", text)
            self.assertIn("log = true # x", text)
            self.assertIn('order = "callers-first"', text)
            self.assertIn("budget_ms = 900", text)


class EditorTests(EditorCase):
    def test_editor_and_config_set_write_identical_bytes(self) -> None:
        for key, value in (
            ("max_complexity", "12"),
            ("hook.budget_ms", "800"),
            ("order", "callees-first"),
            ("exclude_dirs", "x,y"),
        ):
            with self.subTest(key=key):
                self.toml.write_bytes(START)
                self.assertEqual(run_config("set", key, value, config_path=self.toml), 0)
                expected = self.toml.read_bytes()
                self.toml.write_bytes(START)
                code, _, _ = self.edit(self.number_of(key), value, "y", "q")
                self.assertEqual(code, 0)
                self.assertEqual(self.toml.read_bytes(), expected)
                self.assertNotEqual(expected, START)

    def test_menu_shows_real_state_and_source(self) -> None:
        _, lines, _ = self.edit("q")
        text = "\n".join(lines)
        self.assertIn("max_complexity = 9  (file)", text)
        self.assertIn("max_function_lines = 80  (default)", text)
        self.assertIn("hook.log = true  (file)", text)

    def test_ctrl_c_at_each_prompt_leaves_bytes_identical(self) -> None:
        number = self.number_of("max_complexity")
        script = [number, "12", "y"]
        for stop in range(len(script) + 1):
            for exc in (KeyboardInterrupt, EOFError):
                with self.subTest(stop=stop, exc=exc.__name__):
                    self.toml.write_bytes(START)
                    answers = [*script[:stop], exc]
                    if stop == len(script):
                        continue  # the last answer is the write itself
                    code, _, _ = self.edit(*answers)
                    self.assertEqual(code, 130 if exc is KeyboardInterrupt else 0)
                    self.assertEqual(self.toml.read_bytes(), START)

    def test_no_or_enter_at_confirm_writes_nothing(self) -> None:
        number = self.number_of("max_complexity")
        for answer in ("n", "", "maybe"):
            code, lines, _ = self.edit(number, "12", answer, "q")
            self.assertEqual(code, 0)
            self.assertEqual(self.toml.read_bytes(), START)
            self.assertIn("-max_complexity = 9  # why", "\n".join(lines))
            self.assertIn("+max_complexity = 12", "\n".join(lines))

    def test_invalid_value_writes_nothing(self) -> None:
        number = self.number_of("max_complexity")
        _, lines, prompts = self.edit(number, "lots", "q")
        self.assertEqual(self.toml.read_bytes(), START)
        self.assertIn("Invalid value 'lots'", "\n".join(lines))
        self.assertFalse(any("Write this change" in prompt for prompt in prompts))

    def test_overrides_layers_forbid_are_view_only(self) -> None:
        self.toml.write_text('[boundaries]\nlayers = ["a", "b"]\n[[overrides]]\npaths = ["x/*"]\n')
        before = self.toml.read_bytes()
        _, lines, _ = self.edit("q")
        text = "\n".join(lines)
        self.assertIn("layers = [a, b]  [view only]", text)
        self.assertIn("overrides, layers, forbid", text)
        for number in range(1, len(SETTINGS) + 2):
            self.edit(str(number), "q")
        self.assertFalse(any(". layers = " in row for row in lines))
        self.assertEqual(self.toml.read_bytes(), before)

    def test_menu_view_only_when_lock_configs_env_set(self) -> None:
        os.environ["TOPDOWN_LOCK_CONFIGS"] = "1"
        ask, prompts = scripted("1", "5", "y")
        lines: list[str] = []
        code = run_editor(None, ask=ask, say=lines.append)
        self.assertEqual(code, 0)
        self.assertEqual(prompts, [])
        self.assertIn("view only", "\n".join(lines))
        self.assertEqual(self.toml.read_bytes(), START)

    def test_a_loosening_write_says_hooks_do_not_use_it_yet(self) -> None:
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "topdown.toml"], check=True)
        subprocess.run(
            [*git, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], check=True
        )
        number = self.number_of("max_complexity")
        _, lines, _ = self.edit(number, "50", "y", "q")
        self.assertIn(config_editor.HOOKS_WAIT, lines)

    def test_a_tightening_write_says_hooks_use_it(self) -> None:
        number = self.number_of("max_complexity")
        _, lines, _ = self.edit(number, "5", "y", "q")
        self.assertIn(config_editor.HOOKS_USE_NOW, lines)

    def test_editor_never_approves_config(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        number = self.number_of("max_complexity")
        self.edit(number, "5", "y", "q")
        self.assertFalse((self.root / ".topdown").exists())
        refs = subprocess.run(
            ["git", "-C", str(self.root), "for-each-ref"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(refs.stdout, "")
        source = Path(config_editor.__file__).read_text()
        self.assertNotIn("topdown.shell.trust", source)
        self.assertNotIn("run_trust", source)

    def test_rule_level_through_the_menu(self) -> None:
        code, _, _ = self.edit("r", "LLM-03", "off", "y", "q")
        self.assertEqual(code, 0)
        self.assertIn(b'"LLM-03" = "off"', self.toml.read_bytes())


class BareConfigTests(unittest.TestCase):
    def run_cli(
        self, *args: str, stdin: object = subprocess.DEVNULL
    ) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "COLUMNS": "80", "NO_COLOR": "1"}
        env.pop("TOPDOWN_LOCK_CONFIGS", None)
        for colour_force in ("FORCE_COLOR", "CLICOLOR_FORCE", "PY_COLORS", "GITHUB_ACTIONS"):
            env.pop(colour_force, None)
        return subprocess.run(
            [sys.executable, "-m", "topdown", "config", *args],
            input="y\ny\n" if stdin == "input" else None,
            stdin=None if stdin == "input" else stdin,
            capture_output=True,
            text=True,
            cwd=REPO,
            env=env,
            check=False,
        )

    def test_bare_config_without_terminal_prints_usage_exit_2(self) -> None:
        # Recorded from bf689dc before this lane: exit 2, "Missing argument 'action'."
        for mode in (subprocess.DEVNULL, "input"):
            result = self.run_cli(stdin=mode)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Usage: topdown config [OPTIONS] {action} [key] [value]", result.stderr)
            self.assertIn("Missing argument 'action'.", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_bare_config_on_a_terminal_opens_the_menu_and_q_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            toml = Path(tmp) / "topdown.toml"
            toml.write_bytes(START)
            output = self.run_on_pty(Path(tmp), "q\n")
            self.assertIn("Topdown settings", output)
            self.assertEqual(toml.read_bytes(), START)

    def run_on_pty(self, cwd: Path, typed: str) -> str:
        master, slave = pty.openpty()
        env = {**os.environ}
        env.pop("TOPDOWN_LOCK_CONFIGS", None)
        child = subprocess.Popen(
            [sys.executable, "-m", "topdown", "config"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=cwd,
            env={**env, "PYTHONPATH": str(REPO)},
        )
        os.close(slave)
        os.write(master, typed.encode())
        chunks: list[bytes] = []
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    break
                if not data:
                    break
                chunks.append(data)
            elif child.poll() is not None:
                break
        child.wait(timeout=10)
        os.close(master)
        self.assertEqual(child.returncode, 0)
        return b"".join(chunks).decode(errors="replace")

    def test_the_menu_is_no_new_guarded_way_in(self) -> None:
        # A guarded `topdown config` command is stopped by TOPDOWN_LOCK_CONFIGS and by needing a
        # terminal; the bare entry is treated like `config set`: same guard result, same lock.
        bare = guarded_action([["topdown", "config"]])
        setting = guarded_action([["topdown", "config", "set", "max_complexity", "50"]])
        self.assertEqual(bare, setting)


class CommandOutputTests(unittest.TestCase):
    def test_config_show_output_and_exit_unchanged(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_config("bogus")
        self.assertEqual(code, 2)
        self.assertIn("Unknown config action 'bogus'", err.getvalue())


# What `config set` wrote at 6cfca4d for START (captured by exporting that commit). Settings it
# accepted before this lane keep working and keep writing these exact bytes.
NINE = b"# keep this comment\r\n[thresholds]\r\nmax_complexity = 9  # why\r\n"
HOOK_LOG = b"[hook]\r\nlog = true\r\n"
BOUNDARIES = b"\r\n[boundaries]\r\n"
ORACLE_6CFCA4D = (
    ("max_function_lines", "0", NINE + b"max_function_lines = 0\r\n\r\n" + HOOK_LOG),
    ("max_nesting_depth", "0", NINE + b"max_nesting_depth = 0\r\n\r\n" + HOOK_LOG),
    (
        "max_complexity",
        "0",
        b"# keep this comment\r\n[thresholds]\r\nmax_complexity = 0\r\n\r\n" + HOOK_LOG,
    ),
    ("require_tier_tags", "True", NINE + b"require_tier_tags = true\r\n\r\n" + HOOK_LOG),
    (
        "allow_loop_index_names",
        "True",
        NINE + b"allow_loop_index_names = true\r\n\r\n" + HOOK_LOG,
    ),
    (
        "exhaustive_dirs",
        "True",
        NINE + b"\r\n" + HOOK_LOG + BOUNDARIES + b"exhaustive_dirs = true\r\n",
    ),
    (
        "use_default_io_imports",
        "True",
        NINE + b"\r\n" + HOOK_LOG + BOUNDARIES + b"use_default_io_imports = true\r\n",
    ),
)


class AcceptedBeforeTests(EditorCase):
    def test_config_set_keeps_what_6cfca4d_accepted_and_its_bytes(self) -> None:
        for key, value, expected in ORACLE_6CFCA4D:
            with self.subTest(key=key, value=value):
                self.toml.write_bytes(START)
                self.assertEqual(run_config("set", key, value, config_path=self.toml), 0)
                self.assertEqual(self.toml.read_bytes(), expected)

    def test_the_menu_writes_the_same_bytes_for_those_inputs(self) -> None:
        for key, value, expected in ORACLE_6CFCA4D:
            with self.subTest(key=key, value=value):
                self.toml.write_bytes(START)
                self.edit(self.number_of(key), value, "y", "q")
                self.assertEqual(self.toml.read_bytes(), expected)

    def test_hook_budget_zero_stays_invalid(self) -> None:
        self.toml.write_bytes(START)
        self.assertEqual(run_config("set", "hook.budget_ms", "0", config_path=self.toml), 2)
        self.assertEqual(self.toml.read_bytes(), START)


class ConfirmWindowTests(EditorCase):
    def test_a_hand_edit_made_during_the_prompt_is_not_overwritten(self) -> None:
        number = self.number_of("max_complexity")
        hand_edited = START + b"# typed by hand\r\n"
        answers = iter((number, "12", "q"))

        def ask(prompt: str) -> str:
            if prompt.startswith("Write this change"):
                self.toml.write_bytes(hand_edited)
                return "y"
            return next(answers)

        lines: list[str] = []
        self.assertEqual(run_editor(None, ask=ask, say=lines.append), 0)
        self.assertEqual(self.toml.read_bytes(), hand_edited)
        text = "\n".join(lines)
        self.assertIn("changed", text)
        self.assertNotIn("Written to", text)


class SourceWordingTests(EditorCase):
    def test_source_of_names_a_value_inherited_from_the_workspace(self) -> None:
        setting = SETTINGS_BY_KEY["max_function_lines"]
        self.assertEqual(source_of({"thresholds": {"max_function_lines": 3}}, setting), "file")
        self.assertEqual(
            source_of({}, setting, {"thresholds": {"max_function_lines": 42}}), "workspace"
        )
        self.assertEqual(
            source_of(
                {"thresholds": {"max_function_lines": 3}},
                setting,
                {"thresholds": {"max_function_lines": 42}},
            ),
            "file",
        )
        self.assertEqual(source_of({}, setting), "default")

    def test_menu_names_a_value_inherited_from_the_workspace_root(self) -> None:
        (self.root / ".git").mkdir()
        package = self.root / "pkg"
        package.mkdir()
        self.toml.write_bytes(b"[workspace]\n[thresholds]\nmax_function_lines = 42\n")
        (package / "topdown.toml").write_bytes(START)
        os.chdir(package)
        lines: list[str] = []
        run_editor(None, ask=scripted("q")[0], say=lines.append)
        self.assertIn("max_function_lines = 42  (workspace)", "\n".join(lines))


class OverrideWordingTests(EditorCase):
    def test_one_and_many_path_overrides_read_in_the_right_number(self) -> None:
        one = (
            b'[[overrides]]\r\npaths = ["legacy/**"]\r\n'
            b"[overrides.thresholds]\r\nmax_function_lines = 5\r\n"
        )
        two = (
            one
            + b'[[overrides]]\npaths = ["gen/**"]\n[overrides.thresholds]\nmax_function_lines = 9\n'
        )
        self.toml.write_bytes(START + one)
        _, lines, _ = self.edit("q")
        self.assertIn("1 path override changes it for some paths", "\n".join(lines))
        self.toml.write_bytes(START + two)
        _, lines, _ = self.edit("q")
        self.assertIn("2 path overrides change it for some paths", "\n".join(lines))


class TerminalGateTests(unittest.TestCase):
    def gate(self, stdin_tty: bool, stdout_tty: bool) -> bool:
        fake_in, fake_out = mock.Mock(), mock.Mock()
        fake_in.isatty.return_value = stdin_tty
        fake_out.isatty.return_value = stdout_tty
        with (
            mock.patch.object(config_editor.sys, "stdin", fake_in),
            mock.patch.object(config_editor.sys, "stdout", fake_out),
        ):
            return config_editor.is_terminal()

    def test_only_a_terminal_on_both_ends_opens_the_menu(self) -> None:
        self.assertTrue(self.gate(True, True))
        self.assertFalse(self.gate(True, False))
        self.assertFalse(self.gate(False, True))
        self.assertFalse(self.gate(False, False))


class BarePathTests(unittest.TestCase):
    def test_bare_and_config_only_forms_name_the_path(self) -> None:
        self.assertEqual(_bare_config_path([]), "")
        self.assertEqual(_bare_config_path(["--config", "x/topdown.toml"]), Path("x/topdown.toml"))
        self.assertEqual(_bare_config_path(["--config=x/topdown.toml"]), Path("x/topdown.toml"))

    def test_empty_path_and_other_arguments_are_not_bare(self) -> None:
        for args in (
            ["--config="],
            ["--config", ""],
            ["show"],
            ["--config=x", "show"],
            ["--config", "x", "show"],
        ):
            with self.subTest(args=args):
                self.assertIsNone(_bare_config_path(args))


class ConfigPathArgumentTests(unittest.TestCase):
    def invoke(self, *args: str) -> tuple[object, mock.Mock]:
        with (
            mock.patch.object(cli_commands, "is_terminal", return_value=True),
            mock.patch.object(cli_commands, "run_editor", return_value=0) as editor,
        ):
            result = CliRunner().invoke(cli_commands.COMMANDS, ["config", *args])
        return result, editor

    def test_empty_config_path_is_not_the_menu_and_fails_like_6cfca4d(self) -> None:
        result, editor = self.invoke("--config=")
        editor.assert_not_called()
        self.assertEqual(result.exit_code, 2)
        self.assertIn("Missing argument 'action'.", result.output)

    def test_bare_and_path_forms_open_the_menu_on_a_terminal(self) -> None:
        _, editor = self.invoke()
        editor.assert_called_once_with(None)
        _, editor = self.invoke("--config=x/topdown.toml")
        editor.assert_called_once_with(Path("x/topdown.toml"))


if __name__ == "__main__":
    unittest.main()
