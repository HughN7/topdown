"""Second killers for the topdown.toml helpers: approval, unknown keys, guarded edits, the summary.

Most tests call the pure helper directly with a small hand-written input, so each one fails on
its own when the helper is broken, not only through a whole-command run.
"""

from __future__ import annotations

import unittest

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config_approval import (
    APPROVED,
    HEAD_ONLY,
    UNCOMMITTED,
    ApprovalFacts,
    approval_state,
)
from topdown.core.config_checks import unknown_key_lines
from topdown.core.config_guard import (
    MORE_THAN_KEY_REASON,
    Expectation,
    edited_text,
    refusal_line,
    restore_line_endings,
)
from topdown.core.config_summary import WRAP_WIDTH, SettingRow, build_rows, summary_lines
from topdown.shell.config_approval import approval_report
from topdown.shell.trust import write_trust


def _facts(**changes: object) -> ApprovalFacts:
    base = {
        "has_git": True,
        "origin": "base",
        "base_source": "remote",
        "ignored": False,
        "in_head": True,
        "matches_head": True,
        "same_as_approved": True,
    }
    base.update(changes)
    return ApprovalFacts(**base)  # type: ignore[arg-type]


class HeadOnlyStateTests(unittest.TestCase):
    def test_a_base_taken_from_head_is_head_only_not_approved(self) -> None:
        self.assertEqual(approval_state(_facts(base_source="head")), HEAD_ONLY)

    def test_the_same_config_on_a_remote_base_is_approved(self) -> None:
        self.assertEqual(approval_state(_facts(base_source="remote")), APPROVED)


class TrustedThenEditedTests(GitRepoCase):
    def test_a_disk_edit_after_trust_reads_as_uncommitted(self) -> None:
        self.write("a.py", "x = 1\n")
        self.write("topdown.toml", '[rules]\n"CANON-03/arity" = "warn"\n')
        self.commit_all("seed")
        record, _reason = write_trust(self.root)
        self.assertIsNotNone(record)
        self.write("topdown.toml", '[rules]\n"CANON-03/arity" = "block"\n')
        state, line = approval_report(self.root / "topdown.toml")
        self.assertEqual(state, UNCOMMITTED, line)


class UnknownKeyHintTests(unittest.TestCase):
    def test_a_near_miss_gets_a_hint_and_an_unrelated_name_gets_none(self) -> None:
        lines = unknown_key_lines(
            {"thresholds": {"max_function_line": 40, "qzvx_nothing_like_it": 1}}
        )
        near = next(line for line in lines if "max_function_line" in line)
        far = next(line for line in lines if "qzvx_nothing_like_it" in line)
        self.assertIn("did you mean max_function_lines?", near)
        self.assertNotIn("did you mean", far)


class LineEndingRestoreTests(unittest.TestCase):
    def test_a_file_without_a_final_newline_gains_none_when_edited(self) -> None:
        self.assertEqual(restore_line_endings("a = 1\n", "a = 1", "\n"), "a = 1")

    def test_crlf_without_a_final_newline_gains_none_when_edited(self) -> None:
        self.assertEqual(
            restore_line_endings("a = 1\nb = 2\n", "a = 1\r\nb = 2", "\r\n"),
            "a = 1\r\nb = 2",
        )


def _write_also_moves_b(text: str, key: str, value: object) -> tuple[str | None, str | None]:
    return "a = 1\nb = 9\n", None


def _expect_only_a(key: str, value: object) -> Expectation:
    return Expectation(None, frozenset(), (("a", 1),))


class GuardRefusalTests(unittest.TestCase):
    def test_a_write_that_changes_another_key_is_refused_with_its_reason(self) -> None:
        text, error = edited_text(
            "a = 0\nb = 1\n", (("a", 1),), _write_also_moves_b, _expect_only_a
        )
        self.assertIsNone(text)
        self.assertEqual(error, refusal_line("a", MORE_THAN_KEY_REASON))


class SummaryDefaultTests(unittest.TestCase):
    def test_a_spelled_flag_at_its_default_is_not_a_file_setting(self) -> None:
        rows = build_rows(
            {"strict_mode": False},
            {"strict_mode": False},
            frozenset({"strict_mode"}),
            overridden=frozenset(),
            settable=frozenset(),
        )
        self.assertEqual(rows[0].source, "default")

    def test_a_spelled_flag_away_from_its_default_is_a_file_setting(self) -> None:
        rows = build_rows(
            {"strict_mode": True},
            {"strict_mode": False},
            frozenset({"strict_mode"}),
            overridden=frozenset(),
            settable=frozenset(),
        )
        self.assertEqual(rows[0].source, "file")


class SummaryWrapTests(unittest.TestCase):
    def test_a_long_row_wraps_inside_the_summary_width(self) -> None:
        row = SettingRow("k", " ".join(["word"] * 30), "file", "edit topdown.toml", False)
        lines = summary_lines((row,), ())
        self.assertGreater(len(lines), 4, lines)
        self.assertTrue(all(len(line) <= WRAP_WIDTH for line in lines), lines)
