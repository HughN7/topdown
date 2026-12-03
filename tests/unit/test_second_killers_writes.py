"""Second killers for the settings menu and the threshold flag writer.

The menu tests drive `run_editor` and the write step with scripted answers and real file
descriptors. The flag test calls the pure refusal check with a valid file holding one unusual
line break in a comment.
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

from tests.unit.test_config_editor import EditorCase
from topdown.shell import config_editor
from topdown.shell.config_editor import Console, _write_and_report
from topdown.shell.threshold_write import unsafe_edit_reason


class ConfirmAnswerTests(EditorCase):
    def test_an_answer_other_than_yes_writes_nothing(self) -> None:
        before = self.toml.read_bytes()
        number = self.number_of("max_complexity")
        code, lines, _prompts = self.edit(number, "12", "later", "q")
        self.assertEqual(code, 0)
        self.assertEqual(self.toml.read_bytes(), before)
        self.assertIn("Nothing was written.", lines)


class PlannedFromTests(EditorCase):
    def test_a_file_that_differs_from_the_plan_is_not_written(self) -> None:
        before = self.toml.read_bytes()
        lines: list[str] = []
        console = Console(lambda prompt: "", lines.append)
        written = _write_and_report(self.toml, "stale text\n", "[thresholds]\n", console)
        self.assertFalse(written)
        self.assertEqual(self.toml.read_bytes(), before)
        self.assertIn("changed after this change was planned", lines[0])


class TerminalEndsTests(unittest.TestCase):
    def test_a_terminal_on_one_end_only_does_not_open_the_menu(self) -> None:
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        read_end, write_end = os.pipe()
        self.addCleanup(os.close, read_end)
        self.addCleanup(os.close, write_end)
        with (
            os.fdopen(slave, "w", closefd=False) as tty_out,
            os.fdopen(read_end, "r", closefd=False) as pipe_in,
            os.fdopen(write_end, "w", closefd=False) as pipe_out,
        ):
            with (
                mock.patch.object(config_editor.sys, "stdin", pipe_in),
                mock.patch.object(config_editor.sys, "stdout", tty_out),
            ):
                self.assertFalse(config_editor.is_terminal())
            with (
                mock.patch.object(config_editor.sys, "stdin", tty_out),
                mock.patch.object(config_editor.sys, "stdout", pipe_out),
            ):
                self.assertFalse(config_editor.is_terminal())


class UnusualLineBreakTests(unittest.TestCase):
    def test_a_next_line_character_in_a_valid_file_is_refused(self) -> None:
        text = "[thresholds]\n# note\x85here\nhook_budget = 1\n"
        self.assertIn("line break other than LF or CRLF", unsafe_edit_reason(text) or "")
