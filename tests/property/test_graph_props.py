"""Property 10: `deepest_chain` is a longest simple path and returns quickly on small graphs."""

from __future__ import annotations

import time
import unittest

from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.core.rules.canon01_tiers import (  # noqa: E402
    compute_all_pairs_longest_paths,
    compute_chain_depth,
    deepest_chain,
)

MAX_NODES = 8
STEP_BUDGET_SECONDS = 2.0  # a generous wall-clock stand-in for a step budget on 8 nodes


@st.composite
def call_graphs(draw: st.DrawFn) -> tuple[list[tuple[str, int]], dict[tuple[str, int], set]]:
    count = draw(st.integers(min_value=1, max_value=MAX_NODES))
    keys = [(f"fn{index}", index * 10 + 1) for index in range(count)]
    pairs = [(source, target) for source in keys for target in keys]
    edges = draw(st.lists(st.sampled_from(pairs), max_size=len(pairs)))
    graph: dict[tuple[str, int], set] = {key: set() for key in keys}
    for source, target in edges:
        graph[source].add(target)
    return keys, graph


# [L0] Brute-Force Longest Simple Path Length (In Nodes) From `start`, By Plain Recursion
def reference_length(start: tuple[str, int], graph: dict[tuple[str, int], set]) -> int:
    def walk(node: tuple[str, int], seen: frozenset) -> int:
        onward = [walk(nxt, seen | {nxt}) for nxt in graph[node] if nxt not in seen]
        return 1 + max(onward, default=0)

    return walk(start, frozenset({start}))


# [L0] The Pre-Memoization Enumerations, Kept As The Oracle The Fast Versions Must Equal
def old_chain_depth(start, graph):
    max_depth, flag = 0, False
    stack = [(start, 0, frozenset({start}))]
    while stack:
        current, depth, visited = stack.pop()
        callees = graph.get(current, set())
        if depth > max_depth:
            max_depth, flag = depth, bool(callees)
        elif depth == max_depth and callees:
            flag = True
        stack.extend((c, depth + 1, visited | {c}) for c in callees if c not in visited)
    return max_depth, flag


def old_deepest_chain(start, graph):
    best = (start,)
    stack = [best]
    while stack:
        path = stack.pop()
        if len(path) > len(best):
            best = path
        callees = graph.get(path[-1], set())
        stack.extend(path + (c,) for c in sorted(callees, reverse=True) if c not in path)
    return best


# [L0] The Pruned Path Walk In The Same Sorted Order As The Implementation (A Mirror, By Design)
def old_all_pairs(keys, graph):
    dist = {}
    stack = []
    for src in keys:
        stack.extend(
            (src, dst, 1, frozenset({src, dst}))
            for dst in sorted(graph.get(src, set()))
            if dst != src
        )
    while stack:
        src, current, length, visited = stack.pop()
        dist[(src, current)] = max(length, dist.get((src, current), 0))
        stack.extend(
            (src, nxt, length + 1, visited | {nxt})
            for nxt in sorted(graph.get(current, set()))
            if nxt not in visited and length + 1 > dist.get((src, nxt), 0)
        )
    return dist


# [L0] Exact Longest Simple Path Length From `start` To Each Node It Reaches, By Plain Recursion
def exact_lengths(start, graph) -> dict:
    best: dict = {}

    def walk(node, length: int, seen: frozenset) -> None:
        for nxt in graph.get(node, set()):
            if nxt not in seen:
                best[nxt] = max(best.get(nxt, 0), length + 1)
                walk(nxt, length + 1, seen | {nxt})

    walk(start, 0, frozenset({start}))
    return best


# [L0] Random Acyclic Call Graphs On Up To MAX_NODES Functions (Edges Only Point Forward)
@st.composite
def acyclic_call_graphs(
    draw: st.DrawFn,
) -> tuple[list[tuple[str, int]], dict[tuple[str, int], set]]:
    count = draw(st.integers(min_value=1, max_value=MAX_NODES))
    keys = [(f"fn{index}", index * 10 + 1) for index in range(count)]
    pairs = [(keys[low], keys[high]) for low in range(count) for high in range(low + 1, count)]
    edges = draw(st.lists(st.sampled_from(pairs), max_size=len(pairs))) if pairs else []
    graph: dict[tuple[str, int], set] = {key: set() for key in keys}
    for source, target in edges:
        graph[source].add(target)
    return keys, graph


class FastVersionsEqualTheEnumerations(unittest.TestCase):
    @given(call_graphs())
    def test_depth_flag_chain_and_all_pairs_are_identical(self, drawn) -> None:
        keys, graph = drawn
        for start in keys:
            self.assertEqual(compute_chain_depth(start, graph), old_chain_depth(start, graph))
            self.assertEqual(deepest_chain(start, graph), old_deepest_chain(start, graph))
        self.assertEqual(compute_all_pairs_longest_paths(keys, graph), old_all_pairs(keys, graph))


class DeepestChainProperties(unittest.TestCase):
    @given(call_graphs())
    def test_matches_reference_and_is_a_valid_path(self, drawn) -> None:
        keys, graph = drawn
        for start in keys:
            began = time.monotonic()
            chain = deepest_chain(start, graph)
            self.assertLess(time.monotonic() - began, STEP_BUDGET_SECONDS)
            self.assertEqual(chain[0], start)
            self.assertEqual(len(set(chain)), len(chain))
            for caller, callee in zip(chain, chain[1:]):
                self.assertIn(callee, graph[caller])
            self.assertEqual(len(chain), reference_length(start, graph))

    @given(call_graphs())
    def test_chain_depth_agrees_with_the_chain(self, drawn) -> None:
        keys, graph = drawn
        for start in keys:
            depth, _ends_with_call = compute_chain_depth(start, graph)
            self.assertEqual(depth, len(deepest_chain(start, graph)) - 1)


class AllPairsIndependentOfTheEnumeration(unittest.TestCase):
    @given(call_graphs())
    def test_each_length_is_a_real_path_never_above_the_longest(self, drawn) -> None:
        keys, graph = drawn
        found = compute_all_pairs_longest_paths(keys, graph)
        self.assertFalse(found.unknown)  # 8 nodes never exhaust the step budget
        for start in keys:
            exact = exact_lengths(start, graph)
            self.assertEqual({dst for src, dst in found if src == start}, set(exact))
            for dst, longest in exact.items():
                self.assertGreaterEqual(found[(start, dst)], 1)
                self.assertLessEqual(found[(start, dst)], longest)

    @given(acyclic_call_graphs())
    def test_acyclic_graphs_get_the_exact_longest_path_to_every_callee(self, drawn) -> None:
        keys, graph = drawn
        exact = {
            (start, dst): longest
            for start in keys
            for dst, longest in exact_lengths(start, graph).items()
        }
        self.assertEqual(dict(compute_all_pairs_longest_paths(keys, graph)), exact)


if __name__ == "__main__":
    unittest.main()
