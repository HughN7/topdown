"""Order-direction detection: tally order edges each way and propose a direction (R3)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import parse
from tests.unit.test_order_property_reads import PROPS
from topdown.core.config import TopdownConfig
from topdown.core.report.level_proposal import propose_order
from topdown.core.rules.canon01_order import OrderTally, order_edge_tally

LEAF_FIRST = (
    "def leaf() -> int:\n    return 1\n\n\n"
    "def caller() -> int:\n    return leaf()\n\n\n"
    "def top() -> int:\n    return caller() + leaf()\n"
)
TOP_FIRST = (
    "def top() -> int:\n    return caller() + leaf()\n\n\n"
    "def caller() -> int:\n    return leaf()\n\n\n"
    "def leaf() -> int:\n    return 1\n"
)
PING_PONG = "def ping(n):\n    return pong(n)\n\n\ndef pong(n):\n    return ping(n)\n"


def tally(src: str, path: str) -> OrderTally:
    return order_edge_tally(parse(src, path).blocks[0], TopdownConfig())


class OrderTallyTests(unittest.TestCase):
    def test_callees_above(self) -> None:
        self.assertEqual(tally(LEAF_FIRST, "m.py"), OrderTally(0, 3))

    def test_callees_below(self) -> None:
        self.assertEqual(tally(TOP_FIRST, "m.py"), OrderTally(3, 0))

    def test_property_reads_are_not_edges(self) -> None:
        self.assertEqual(tally(PROPS, "Props.swift"), OrderTally(0, 0))

    def test_cycles_are_not_edges(self) -> None:
        self.assertEqual(tally(PING_PONG, "m.py"), OrderTally(0, 0))

    def test_overload_edge_is_not_counted(self) -> None:
        src = (
            "struct A {\n    func f(_ a: Int) -> Int {\n        return a\n    }\n\n"
            "    func f(_ s: String) -> Int {\n        return f(1)\n    }\n}\n"
        )
        self.assertEqual(tally(src, "A.swift"), OrderTally(0, 0))

    def test_test_path_counts_nothing(self) -> None:
        self.assertEqual(tally(LEAF_FIRST, "tests/test_m.py"), OrderTally(0, 0))


class ProposeOrderTests(unittest.TestCase):
    def test_cases(self) -> None:
        cases = {
            (4, 6): "callees-first",
            (4, 5): "callers-first",
            (5, 6): "callers-first",
            (0, 10): "callees-first",
            (0, 0): "callers-first",
            (0, 9): "callers-first",
            (40, 60): "callees-first",
            (41, 59): "callers-first",
            (10, 0): "callers-first",
        }
        for pair, want in cases.items():
            with self.subTest(pair=pair):
                self.assertEqual(propose_order(OrderTally(*pair)), want)
