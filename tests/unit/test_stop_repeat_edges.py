"""Stop repeat short form: the edges that must print the full capped text."""

from __future__ import annotations

import io
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config import ThresholdConfig, TopdownConfig
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict
from topdown.shell import stop_check
from topdown.shell.base_config import BaseOrigin
from topdown.shell.config_origin import OFF_HINT_TAIL, without_spent_tier_hint
from topdown.shell.git import BaseRef
from topdown.shell.hook_basis import HookBasis
from topdown.shell.hook_report import MAX_VIOLATION_LINES, OVERFLOW, cap_lines, per_rule_lines
from topdown.shell.stop_check import MAX_SHORT_LINES, _Judged, _listed_blocks
from topdown.shell.trust import write_trust

T = "[thresholds]\nrequire_tier_tags = false\n"
NESTED_TWO = (
    "def first(a: int) -> int:\n    return (1 if a else 2) if a else 3\n\n\n"
    "def second(a: int) -> int:\n    return (4 if a else 5) if a else 6\n"
)


def _findings(count: int) -> tuple[Violation, ...]:
    return tuple(
        Violation("a.py", line, "CANON-05", f"msg {line} -> hint", category="x", symbol="f")
        for line in range(1, count + 1)
    )


class ListedBlocksTests(GitRepoCase):
    def test_a_repeat_is_short_up_to_the_cap(self) -> None:
        verdict = HookVerdict(_findings(MAX_SHORT_LINES), (), ())
        lines = _listed_blocks(verdict, repeated=True, held_back=False)
        self.assertIn("same 100 findings", lines[-1])
        self.assertEqual(len(lines), MAX_SHORT_LINES + 1)

    def test_one_repeated_finding_says_finding_not_findings(self) -> None:
        verdict = HookVerdict(_findings(1), (), ())
        lines = _listed_blocks(verdict, repeated=True, held_back=False)
        self.assertIn("same 1 finding as the last blocked Stop", lines[-1])
        self.assertNotIn("findings", lines[-1])

    def test_past_the_cap_the_full_capped_text_prints(self) -> None:
        verdict = HookVerdict(_findings(MAX_SHORT_LINES + 1), (), ())
        lines = _listed_blocks(verdict, repeated=True, held_back=False)
        expected = cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW)
        self.assertEqual(lines, expected)
        self.assertFalse(any("as the last blocked Stop" in line for line in lines))

    def test_held_back_prints_full_text_even_when_repeated(self) -> None:
        verdict = HookVerdict(_findings(2), (), ())
        lines = _listed_blocks(verdict, repeated=True, held_back=True)
        self.assertIn("block a.py:1:", lines[0])

    def _emit(self, *, config_errors: tuple[str, ...], unchecked: tuple[str, ...]) -> str:
        judged = _Judged(HookVerdict(_findings(2), (), ()), "", 1, unchecked=unchecked)
        report = stop_check._Report(Path("."), mock.Mock(), ())
        err = io.StringIO()
        with redirect_stderr(err):
            code = stop_check._emit(
                judged, (), config_errors, report, report_only=False, repeated=True
            )
        self.assertEqual(code, 2)
        return err.getvalue()

    def test_a_repeat_with_a_config_error_prints_in_full(self) -> None:
        text = self._emit(config_errors=("topdown.toml: bad",), unchecked=())
        self.assertIn("block a.py:1:", text)
        self.assertNotIn("same 2 findings", text)

    def test_a_repeat_with_an_unfinished_check_prints_in_full(self) -> None:
        text = self._emit(config_errors=(), unchecked=("b.py",))
        self.assertIn("block a.py:1:", text)
        self.assertNotIn("same 2 findings", text)

    def test_a_clean_repeat_is_short(self) -> None:
        text = self._emit(config_errors=(), unchecked=())
        self.assertIn("same 2 findings", text)


class SpentHintTests(GitRepoCase):
    def _basis(self, approved: bool, disk: bool) -> HookBasis:
        def config(value: bool) -> TopdownConfig:
            return replace(TopdownConfig(), thresholds=ThresholdConfig(require_tier_tags=value))

        origin: BaseOrigin = "base"
        return HookBasis(
            BaseRef("origin/main", "remote"), config(disk), config(approved), "a", "a", origin
        )

    def _hinted(self) -> tuple[Violation, ...]:
        message = "missing tier tag -> add it" + OFF_HINT_TAIL
        return (Violation("a.py", 1, "CANON-01", message, category="tier-tag"),)

    def test_the_spent_hint_is_dropped_only_when_the_disk_already_sets_it(self) -> None:
        stripped = without_spent_tier_hint(self._hinted(), self._basis(True, False))
        self.assertNotIn(OFF_HINT_TAIL, stripped[0].message)

    def test_the_hint_stays_when_approved_does_not_require_tags(self) -> None:
        for approved, disk in ((False, False), (False, True), (True, True)):
            with self.subTest(approved=approved, disk=disk):
                kept = without_spent_tier_hint(self._hinted(), self._basis(approved, disk))
                self.assertEqual(kept, self._hinted())


class GuardThenRepeatTests(GitRepoCase):
    def test_a_guard_stop_then_a_repeated_stop_keeps_the_exit_codes(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", "def f(a: int) -> int:\n    return a\n")
        self.commit_all()
        write_trust(self.root)
        self.write("b.py", NESTED_TWO)
        first = self.stop(session_id="s1")
        guard = self.stop(session_id="s1", stop_hook_active=True)
        third = self.stop(session_id="s1")
        self.assertEqual((first.returncode, guard.returncode, third.returncode), (2, 0, 2))
        self.assertIn("block b.py:2:", first.stderr)
        self.assertIn("2 block finding(s) remain", guard.stdout)
        self.assertNotIn("same 2 findings", guard.stdout + guard.stderr)
        self.assertIn("block b.py:2:", third.stderr)  # a guard run stores no hash: full text
        self.assertNotIn("same 2 findings", third.stderr)
