"""Call-chain depth: acyclic reach is exact and fast; a tangled cycle reports depth unknown."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.unit._oracle import parse
from topdown.core.config import load_config_from_toml
from topdown.core.report.tier_bounds import block_tier_bounds
from topdown.core.rules import canon01_chains
from topdown.core.rules.canon01_chains import (
    PathLengths,
    chain_depths,
    compute_all_pairs_longest_paths,
    full_chain,
)
from topdown.core.rules.canon01_tiers import check_tier_tags, compute_tier_bounds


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


def tangled_source(size: int) -> str:
    """A module of `size` functions that all call each other: a dense mutual-recursion cluster."""
    parts = []
    for number in range(size):
        calls = "".join(f"    f{other}(x)\n" for other in range(size) if other != number)
        parts.append(f"def f{number}(x):\n{calls}    return x\n")
    return "\n\n".join(parts)


TIER_CONFIG = load_config_from_toml("[thresholds]\nrequire_tier_tags = true\n", "/repo")[0]


class AllPairsBudgetTests(unittest.TestCase):
    def test_exhausted_walk_names_the_start_and_everything_it_reaches(self) -> None:
        graph = tangled_below_a_start(14)
        keys = list(graph)
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 20):
            found = compute_all_pairs_longest_paths(keys, graph)
        self.assertIsInstance(found, PathLengths)
        self.assertEqual(found.unknown, frozenset(keys))

    def test_partial_lengths_are_real_lower_bounds(self) -> None:
        graph = tangled_below_a_start(8)
        keys = list(graph)
        exact = compute_all_pairs_longest_paths(keys, graph)
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 10):
            partial = compute_all_pairs_longest_paths(keys, graph)
        self.assertTrue(partial.unknown)
        for pair, length in partial.items():
            self.assertLessEqual(length, exact[pair])

    def test_a_walk_inside_the_budget_is_exact_and_unflagged(self) -> None:
        graph = tangled_below_a_start(5)
        found = compute_all_pairs_longest_paths(list(graph), graph)
        self.assertEqual(found.unknown, frozenset())
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 10**9):
            self.assertEqual(found, compute_all_pairs_longest_paths(list(graph), graph))

    def test_acyclic_starts_are_never_flagged_whatever_the_budget(self) -> None:
        graph = dense_acyclic(40, 4)
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 1):
            found = compute_all_pairs_longest_paths(list(graph), graph)
        self.assertEqual(found.unknown, frozenset())
        self.assertEqual(found[(key_of(0), key_of(39))], 39)

    def test_only_the_tangle_is_flagged_not_unrelated_functions(self) -> None:
        graph = {**tangled_below_a_start(10), key_of(50): {key_of(51)}, key_of(51): set()}
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 15):
            found = compute_all_pairs_longest_paths(list(graph), graph)
        self.assertNotIn(key_of(50), found.unknown)
        self.assertNotIn(key_of(51), found.unknown)
        self.assertIn(key_of(0), found.unknown)


class UnknownTierBoundsTests(unittest.TestCase):
    def _block(self, size: int = 7, tags: str = "") -> object:
        return parse(tags + tangled_source(size), "tangled.py").blocks[0]

    def test_unknown_functions_claim_no_tier_range(self) -> None:
        block = self._block()
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 5):
            bounds = block_tier_bounds(block)
        self.assertTrue(all(item.unknown for item in bounds.values()))
        self.assertTrue(
            all(item.valid_tiers == ["L0", "L1", "L2", "L3"] for item in bounds.values())
        )

    def test_measured_functions_are_not_marked_unknown(self) -> None:
        bounds = block_tier_bounds(self._block(3))
        self.assertFalse(any(item.unknown for item in bounds.values()))

    def test_missing_tags_are_reported_honestly_and_nothing_else_is_invented(self) -> None:
        block = self._block()
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 5):
            found = check_tier_tags(block, TIER_CONFIG)
        self.assertEqual(len(found), 7)
        for violation in found:
            self.assertIn("too tangled to measure", violation.message)
            self.assertNotIn("(valid:", violation.message)

    def test_a_tag_is_neither_blocked_nor_passed_by_a_guessed_range(self) -> None:
        source = tangled_source(7).replace("def f0", "# [L2] first\ndef f0")
        block = parse(source, "tangled.py").blocks[0]
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 5):
            found = check_tier_tags(block, TIER_CONFIG)
        self.assertNotIn(2, [item.line for item in found if "f0" in item.message])
        self.assertFalse([item for item in found if "outside valid tier range" in item.message])

    def test_tags_that_only_a_measured_distance_could_fault_are_not_guessed_at(self) -> None:
        source = tangled_source(7)
        for number in range(7):
            source = source.replace(f"def f{number}(", f"# [L1] step\ndef f{number}(")
        block = parse(source, "tangled.py").blocks[0]
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 5):
            self.assertEqual(check_tier_tags(block, TIER_CONFIG), [])

    def test_a_leaf_tag_on_a_caller_is_still_certain(self) -> None:
        source = tangled_source(7).replace("def f0", "# [L3] leaf\ndef f0")
        block = parse(source, "tangled.py").blocks[0]
        with mock.patch.object(canon01_chains, "WALK_STEP_BUDGET", 5):
            found = check_tier_tags(block, TIER_CONFIG)
        self.assertTrue([item for item in found if "tagged [L3] (leaf)" in item.message])

    def test_compute_tier_bounds_on_a_plain_dict_stays_exact(self) -> None:
        keys = [key_of(0), key_of(1)]
        bounds = compute_tier_bounds(keys, {(keys[0], keys[1]): 1}, declared_tags={})
        self.assertFalse(bounds[keys[0]].unknown)


if __name__ == "__main__":
    unittest.main()
