"""CANON-08 waiver reasons: a reason needs at least three words to suppress anything."""

from __future__ import annotations

import unittest

from topdown.core.ir.comments import _directive_from_match, reason_text
from topdown.core.models import Violation
from topdown.core.rules.suppress import MISSING_REASON_MESSAGE

from ._oracle import check_source

NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
NESTED_KEY = "CANON-05/nested-ternary"
MISSING_KEY = "CANON-08/missing-reason"


def _waived(reason_clause: str) -> list[Violation]:
    return check_source(
        f"# topdown-ignore(CANON-05/nested-ternary, {reason_clause})\n" + NESTED, "src/m.py"
    )


def _keys(violations: list[Violation]) -> set[str]:
    return {f"{v.rule}/{v.category}" if v.category else v.rule for v in violations}


class WaiverReasonTests(unittest.TestCase):
    def _assert_suppresses_nothing(self, reason_clause: str) -> None:
        violations = _waived(reason_clause)
        self.assertIn(NESTED_KEY, _keys(violations))
        missing = [v for v in violations if v.category == "missing-reason"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0].rule, "CANON-08")
        self.assertEqual(missing[0].line, 1)
        self.assertEqual(missing[0].message, MISSING_REASON_MESSAGE)

    def test_one_word_reason_suppresses_nothing(self) -> None:
        self._assert_suppresses_nothing('reason="legacy"')

    def test_two_word_reason_suppresses_nothing(self) -> None:
        self._assert_suppresses_nothing('reason="legacy table"')

    def test_three_word_reason_suppresses(self) -> None:
        violations = _waived('reason="legacy wire format"')
        self.assertNotIn(NESTED_KEY, _keys(violations))
        self.assertNotIn(MISSING_KEY, _keys(violations))

    def test_single_quoted_three_word_reason_suppresses(self) -> None:
        violations = _waived("reason='one two three'")
        self.assertNotIn(NESTED_KEY, _keys(violations))
        self.assertNotIn(MISSING_KEY, _keys(violations))

    def test_word_count_ignores_surrounding_and_repeated_spaces(self) -> None:
        self.assertFalse(_directive_from_match(1, 'CANON-05, reason="  a   b  "').has_reason)
        self.assertTrue(_directive_from_match(1, 'CANON-05, reason="a b c"').has_reason)

    def test_punctuation_only_reason_suppresses_nothing(self) -> None:
        self._assert_suppresses_nothing('reason="- - -"')

    def test_ellipsis_reason_suppresses_nothing(self) -> None:
        self._assert_suppresses_nothing('reason="... ... ..."')

    def test_non_ascii_three_word_reason_suppresses(self) -> None:
        violations = _waived('reason="lösung für später"')
        self.assertNotIn(NESTED_KEY, _keys(violations))
        self.assertNotIn(MISSING_KEY, _keys(violations))

    def test_reason_text_returns_first_reason_argument(self) -> None:
        self.assertEqual(reason_text('CANON-05, reason="a b c"'), "a b c")
        self.assertEqual(reason_text("CANON-05, reason='d e f'"), "d e f")
        self.assertEqual(reason_text("CANON-05"), "")
