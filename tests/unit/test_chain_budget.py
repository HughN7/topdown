"""Call-chain depth: acyclic reach is exact and fast; a tangled cycle reports depth unknown."""

from __future__ import annotations

import unittest
from unittest import mock

from topdown.core.rules import canon01_chains
from topdown.core.rules.canon01_chains import chain_depths, full_chain


def key_of(number: int) -> tuple[str, int]:
    return (f"fn{number}", number * 10 + 1)


def dense_acyclic(size: int, fan: int) -> dict:
    return {
        key_of(number): {key_of(other) for other in range(number + 1, min(size, number + 1 + fan))}
        for number in range(size)
    }


def tangled_below_a_start(size: int) -> dict:
    # fn0 is not in a cycle but calls into a complete graph on fn1..fn(size-1).
    cluster = {
        key_of(number): {key_of(other) for other in range(1, size) if other != number}
        for number in range(1, size)
    }
    return {key_of(0): {key_of(1)}, **cluster}


class ChainBudgetTests(unittest.TestCase):
    def test_dense_acyclic_graph_is_exact_and_immediate(self) -> None:
        graph = dense_acyclic(60, 4)
        table = chain_depths([key_of(0)], graph)
        self.assertEqual(table[key_of(0)].depth, 59)
        self.assertFalse(table[key_of(0)].unknown)
        self.assertEqual(len(full_chain(key_of(0), table)), 60)

    def test_exhausted_budget_reports_unknown_not_a_pass(self) -> None:
        graph = tangled_below_a_start(14)
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 500):
            found = chain_depths([key_of(0)], graph)[key_of(0)]
        self.assertTrue(found.unknown)
        self.assertGreaterEqual(found.depth, 1)

    def test_unknown_survives_a_second_graph_and_keeps_the_best_found_depth(self) -> None:
        graph = tangled_below_a_start(12)
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 200):
            table = chain_depths([key_of(0), key_of(1)], graph)
        self.assertTrue(table[key_of(0)].unknown)
        self.assertTrue(table[key_of(1)].unknown)
        self.assertEqual(len(set(full_chain(key_of(0), table))), len(full_chain(key_of(0), table)))

    def test_small_cyclic_graph_finishes_exactly(self) -> None:
        graph = tangled_below_a_start(5)
        found = chain_depths([key_of(0)], graph)[key_of(0)]
        self.assertFalse(found.unknown)
        self.assertEqual(found.depth, 4)

    def test_equal_depth_ties_pick_the_smallest_callee(self) -> None:
        graph = {
            key_of(0): {key_of(2), key_of(1)},
            key_of(1): {key_of(3)},
            key_of(2): {key_of(3)},
            key_of(3): set(),
        }
        table = chain_depths([key_of(0)], graph)
        self.assertEqual(full_chain(key_of(0), table), (key_of(0), key_of(1), key_of(3)))


if __name__ == "__main__":
    unittest.main()
