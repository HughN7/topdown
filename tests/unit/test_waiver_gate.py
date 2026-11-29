"""R6 waiver gate: a topdown-ignore absent at the base ref is pending and does not suppress."""

from __future__ import annotations

import unittest

from topdown.core.config import load_config_from_toml
from topdown.core.models import Violation
from topdown.core.report.waiver_gate import pending_waiver_lines, waiver_key, without_waivers
from topdown.core.rules.registry import evaluate_parsed_file

from ._oracle import parse

W = '# topdown-ignore(CANON-05/nested-ternary, reason="legacy wire format")\n'
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
NESTED_KEY = "CANON-05/nested-ternary"


def _keys(violations: tuple[Violation, ...]) -> set[str]:
    return {f"{v.rule}/{v.category}" if v.category else v.rule for v in violations}


class WaiverGateTests(unittest.TestCase):
    def test_waiver_key_strips_whitespace_inside_arguments(self) -> None:
        self.assertEqual(
            waiver_key('# topdown-ignore( CANON-05/nested-ternary , reason="a b c")'),
            'topdown-ignore(CANON-05/nested-ternary,reason="abc")',
        )

    def test_waiver_key_is_none_without_a_directive(self) -> None:
        self.assertIsNone(waiver_key("def f(a: int) -> int:"))

    def test_no_base_makes_every_directive_pending(self) -> None:
        self.assertEqual(pending_waiver_lines(parse(W + NESTED, "src/m.py"), None), (1,))

    def test_moved_and_respaced_directive_matches_base(self) -> None:
        base = "\n\n" + W.replace("(", "( ") + NESTED
        parsed = parse(W + NESTED, "src/m.py")
        self.assertEqual(pending_waiver_lines(parsed, base), ())

    def test_form_feed_on_first_line_does_not_shift_directive_lines(self) -> None:
        # str.splitlines() treats \f as a line break, which would move the waiver off line 2.
        source = "\f\n" + W + NESTED
        parsed = parse(source, "src/m.py")
        self.assertEqual(pending_waiver_lines(parsed, source), ())

    def test_second_identical_directive_is_pending(self) -> None:
        current = W + NESTED + "\n\n" + W + NESTED.replace("f(", "g(")
        parsed = parse(current, "src/m.py")
        # The second directive sits on file line 6; the brief's (5,) miscounts the blank lines.
        self.assertEqual(pending_waiver_lines(parsed, W + NESTED), (6,))

    def test_changed_reason_is_pending(self) -> None:
        base = W.replace("wire format", "wire formats") + NESTED
        parsed = parse(W + NESTED, "src/m.py")
        self.assertEqual(pending_waiver_lines(parsed, base), (1,))

    def test_pending_waiver_does_not_suppress_in_hooks(self) -> None:
        cfg = load_config_from_toml("require_tier_tags = false\n", "")[0]
        parsed = parse(W + NESTED, "src/m.py")
        self.assertNotIn(NESTED_KEY, _keys(evaluate_parsed_file(parsed, cfg)))
        ungated = evaluate_parsed_file(without_waivers(parsed, (1,)), cfg)
        nested = [v for v in ungated if v.rule == "CANON-05" and v.category == "nested-ternary"]
        self.assertEqual(len(nested), 1)
        self.assertEqual(nested[0].level, "block")
        self.assertNotIn("CANON-08", {v.rule for v in ungated})
