"""Second killers for the CANON-01 chain sorts: callees arrive in a fixed order, not a set order.

A set's iteration order follows PYTHONHASHSEED, so these tests hand the walk a tuple whose order
the test chooses. The walk must give the same answer for either order.
"""

from __future__ import annotations

import itertools
import unittest

from topdown.core.rules.canon01_chains import (
    chain_depths,
    compute_all_pairs_longest_paths,
    full_chain,
)


class _Ordered(tuple):
    """Callees in the order written: `sorted` may reorder them, a plain loop may not."""


START, BRANCH_A, BRANCH_B, SINK = ("START", 1), ("BRANCH_A", 2), ("BRANCH_B", 3), ("SINK", 4)
NODES = [("N", position) for position in range(6)]


def _best_chain(first_callee: object, second_callee: object) -> tuple[object, ...]:
    graph = {
        START: _Ordered((first_callee, second_callee)),
        BRANCH_A: _Ordered((SINK,)),
        BRANCH_B: _Ordered((SINK,)),
        SINK: _Ordered((START,)),
    }
    return full_chain(START, chain_depths([START], graph))


def _all_pairs(reverse: bool) -> dict[object, int]:
    edges = {
        NODES[0]: {NODES[1], NODES[2], NODES[3]},
        NODES[1]: {NODES[0], NODES[2]},
        NODES[2]: {NODES[4]},
        NODES[3]: {NODES[0], NODES[1], NODES[5]},
        NODES[4]: {NODES[0], NODES[1], NODES[5]},
        NODES[5]: {NODES[3], NODES[4], NODES[5]},
    }
    graph = {key: _Ordered(sorted(value, reverse=reverse)) for key, value in edges.items()}
    return dict(compute_all_pairs_longest_paths(NODES, graph))


class CycleWalkOrderTests(unittest.TestCase):
    def test_best_chain_is_the_same_whatever_order_callees_arrive_in(self) -> None:
        self.assertEqual(_best_chain(BRANCH_A, BRANCH_B), _best_chain(BRANCH_B, BRANCH_A))
        self.assertEqual(_best_chain(BRANCH_A, BRANCH_B), (START, BRANCH_A, SINK))

    def test_three_tied_branches_give_one_chain_in_every_order(self) -> None:
        branches = [("LEFT", 5), ("MIDDLE", 6), ("RIGHT", 7)]
        chains = set()
        for ordering in itertools.permutations(branches):
            graph = {
                START: _Ordered(ordering),
                **{branch: _Ordered((SINK,)) for branch in branches},
                SINK: _Ordered((START,)),
            }
            chains.add(full_chain(START, chain_depths([START], graph)))
        self.assertEqual(len(chains), 1, chains)


class AcyclicTieOrderTests(unittest.TestCase):
    def _acyclic_chain(self, ordering: tuple[object, ...]) -> tuple[object, ...]:
        graph = {START: _Ordered(ordering), SINK: _Ordered(())}
        graph.update({branch: _Ordered((SINK,)) for branch in ordering})
        return full_chain(START, chain_depths([START], graph))

    def test_the_smallest_of_two_tied_callees_wins_when_listed_last(self) -> None:
        self.assertEqual(self._acyclic_chain((BRANCH_B, BRANCH_A)), (START, BRANCH_A, SINK))

    def test_three_tied_callees_give_the_smallest_in_every_order(self) -> None:
        branches = (BRANCH_A, BRANCH_B, ("BRANCH_C", 8))
        chains = {self._acyclic_chain(order) for order in itertools.permutations(branches)}
        self.assertEqual(chains, {(START, BRANCH_A, SINK)})


class PathWalkOrderTests(unittest.TestCase):
    def test_all_pairs_lengths_do_not_depend_on_callee_order(self) -> None:
        self.assertEqual(_all_pairs(reverse=False), _all_pairs(reverse=True))
