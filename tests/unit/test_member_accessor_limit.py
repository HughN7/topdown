"""An accessor body is at most three code lines: three still exempts, four and ten do not."""

from __future__ import annotations

import unittest

from tests.unit.test_member_accessor_rules import type_members
from tests.unit.test_order_property_reads import order_findings
from topdown.core.rules.canon01_size import body_code_lines
from topdown.core.rules.member_exemptions import is_short_getter

AT_LIMIT_TERMS = 2  # two terms of one expression make a three-code-line body
OVER_LIMIT_TERMS = (3, 9)  # four and ten code lines


# [L0] A Rust Type Whose Getter `total` Is One Expression Spread Over `terms` Lines, Read Below
def rust_source(terms: int) -> str:
    lines = " +\n".join(f"        self.base * {index}" for index in range(terms))
    return (
        "struct Bag { base: u32 }\n\nimpl Bag {\n"
        f"    fn total(&self) -> u32 {{\n{lines}\n    }}\n\n"
        "    pub fn label(&self) -> bool {\n        self.total() > 0\n    }\n}\n"
    )


class AccessorLimitTests(unittest.TestCase):
    def _total(self, terms: int) -> tuple[bool, int]:
        block, _, members = type_members(rust_source(terms), "src/bag.rs")
        return is_short_getter(block, members["total"]), body_code_lines(block, members["total"])

    def test_three_line_getter_is_an_accessor(self) -> None:
        self.assertEqual(self._total(AT_LIMIT_TERMS), (True, 3))

    def test_four_and_ten_line_bodies_are_not_accessors(self) -> None:
        for terms, lines in zip(OVER_LIMIT_TERMS, (4, 10), strict=True):
            with self.subTest(lines=lines):
                self.assertEqual(self._total(terms), (False, lines))

    def test_reading_a_three_line_getter_below_it_is_no_order_edge(self) -> None:
        self.assertEqual(order_findings(rust_source(AT_LIMIT_TERMS), "src/bag.rs"), [])

    def test_reading_a_longer_getter_is_an_ordinary_order_edge(self) -> None:
        for terms in OVER_LIMIT_TERMS:
            with self.subTest(terms=terms):
                self.assertEqual(len(order_findings(rust_source(terms), "src/bag.rs")), 1)


if __name__ == "__main__":
    unittest.main()
