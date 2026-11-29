"""Findings carry the number their message prints (Violation.measure), which equality ignores."""

from __future__ import annotations

import re
import unittest

from topdown.core.models import Violation

from ._oracle import check_source

PATH = "src/m.py"
COMPLEXITY_TOML = "require_tier_tags = false\n[thresholds]\nmax_complexity = 1\n"


def _only(found: list[Violation], category: str) -> Violation:
    matches = [entry for entry in found if entry.category == category]
    assert len(matches) == 1, [entry.message for entry in matches]
    return matches[0]


class ViolationMeasureTests(unittest.TestCase):
    def test_arity_measure(self) -> None:
        found = check_source("def f(a, b, c, d, e, g):\n    return a\n", PATH)
        self.assertEqual(_only(found, "arity").measure, 6)

    def test_nesting_measure(self) -> None:
        source = (
            "def f(x: int) -> int:\n"
            "    if x > 1:\n"
            "        if x > 2:\n"
            "            if x > 3:\n"
            "                if x > 4:\n"
            "                    return x\n"
            "    return 0\n"
        )
        entry = _only(check_source(source, PATH), "nesting-max")
        printed = int(re.search(r"nesting depth (\d+)", entry.message).group(1))
        self.assertEqual(entry.measure, printed)
        self.assertGreaterEqual(entry.measure, 4)

    def test_fn_lines_measure(self) -> None:
        body = "".join(f"    v{n} = {n}\n" for n in range(85))
        entry = _only(check_source("def f():\n" + body, PATH), "fn-lines")
        printed = int(re.search(r"is (\d+) body lines", entry.message).group(1))
        self.assertEqual(entry.measure, printed)

    def test_complexity_measure(self) -> None:
        source = (
            "def f(x: int) -> int:\n"
            "    if x > 1:\n"
            "        if x > 2:\n"
            "            return x\n"
            "    return 0\n"
        )
        entry = _only(check_source(source, PATH, toml_text=COMPLEXITY_TOML), "complexity")
        self.assertEqual(
            entry.measure, int(re.search(r"cognitive complexity (\d+)", entry.message).group(1))
        )

    def test_measure_ignored_by_equality(self) -> None:
        self.assertEqual(
            Violation("a", 1, "CANON-03", "m", "arity", measure=6),
            Violation("a", 1, "CANON-03", "m", "arity", measure=9),
        )


if __name__ == "__main__":
    unittest.main()
