"""Property 10: `deepest_chain` is a longest simple path and returns quickly on small graphs."""

from __future__ import annotations

import time
import unittest

from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.core.rules.canon01_tiers import compute_chain_depth, deepest_chain  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
