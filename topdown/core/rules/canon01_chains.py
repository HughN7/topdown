"""CANON-01 call-chain math in polynomial time on acyclic graphs (pure).

Longest simple paths are exact and memoized wherever the reachable graph has no mutual recursion.
Starts that can reach a cycle fall back to the path walk under a step budget; running out of
budget is reported as "unknown", never as a pass. The all-pairs table carries the same budget:
a start whose walk runs out keeps the (real, lower-bound) lengths found so far and is named,
with everything it reaches, in `PathLengths.unknown`.
"""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.graph.tarjan import compute_tarjan_sccs
from topdown.core.models import CallGraph, FnKey, FnPair

WALK_STEP_BUDGET = 400_000


class PathFrame(NamedTuple):
    """One DFS frame while measuring longest simple call paths."""

    src: FnKey
    current: FnKey
    length: int
    visited: frozenset[FnKey]


class ChainDepth(NamedTuple):
    """Deepest call chain from one function: its depth, end-has-callee flag and (maybe) a cap."""

    depth: int
    leaf_calls_local: bool
    unknown: bool
    onward: FnKey | None  # next step of the best chain (acyclic reach); read it via full_chain
    walked: tuple[FnKey, ...]  # the whole best chain (cyclic reach, found by walking)


class PathLengths(dict[FnPair, int]):
    """Longest simple-path lengths by (start, callee); `unknown` lists functions not fully measured.

    Every length present is a real path, so it is a lower bound; a pair may be missing or short
    only for a function in `unknown`. Equal to a plain dict with the same pairs.
    """

    def __init__(self, lengths: dict[FnPair, int], unknown: frozenset[FnKey] = frozenset()) -> None:
        super().__init__(lengths)
        self.unknown = unknown


class _Shape(NamedTuple):
    order: list[FnKey]  # callees before callers
    cyclic: frozenset[FnKey]  # in a mutual-recursion cycle, or able to reach one


# [L1] Deepest Chain From Each Start (Exact On Acyclic Reach; Budgeted Walk Otherwise)
def chain_depths(starts: list[FnKey], call_graph: CallGraph) -> dict[FnKey, ChainDepth]:
    shape = _shape(call_graph, starts)
    table = _memoized_depths(shape, call_graph)
    for start in starts:
        if start in shape.cyclic:
            table[start] = _budgeted_walk(start, call_graph)
    return table


# [L1] The Whole Best Chain From One Start, Followed Step By Step Through The Table
def full_chain(start: FnKey, table: dict[FnKey, ChainDepth]) -> tuple[FnKey, ...]:
    if table[start].walked:
        return table[start].walked
    chain = [start]
    while (step := table[chain[-1]].onward) is not None:
        chain.append(step)
    return tuple(chain)


# [L1] Longest Simple Call Path Length To Every Reachable Callee, From Each Start
def compute_all_pairs_longest_paths(starts: list[FnKey], call_graph: CallGraph) -> PathLengths:
    shape = _shape(call_graph, starts)
    rank = {key: position for position, key in enumerate(shape.order)}
    dist: dict[FnPair, int] = {}
    exhausted: list[FnKey] = []
    for src in starts:
        if src not in shape.cyclic:
            dist.update(_acyclic_lengths(src, call_graph, rank))
            continue
        found, finished = _path_walk_lengths(src, call_graph)
        dist.update(found)
        if not finished:
            exhausted.append(src)
    return PathLengths(
        dist, frozenset(_reachable(exhausted, call_graph)) if exhausted else frozenset()
    )


# [L2] Order And Cycle Taint Of Every Function Reachable From The Starts
def _shape(call_graph: CallGraph, starts: list[FnKey]) -> _Shape:
    nodes = _reachable(starts, call_graph)
    names = {key: str(position) for position, key in enumerate(nodes)}
    key_of = {name: key for key, name in names.items()}
    deps: dict[str, tuple[str, ...]] = {}
    for key in nodes:
        deps[names[key]] = tuple(names[callee] for callee in call_graph.get(key, ()))
    tarjan = compute_tarjan_sccs(tuple(names.values()), deps)
    order = sorted(nodes, key=lambda key: tarjan.phases[names[key]])
    cyclic: set[FnKey] = {key_of[name] for name, cycle in tarjan.cycle_ids.items() if cycle}
    for key in order:
        if any(callee in cyclic for callee in call_graph.get(key, ())):
            cyclic.add(key)
    return _Shape(order, frozenset(cyclic))


# [L2] Depth, End Flag And Best Chain For Every Cycle-Free Function, Callees First
def _memoized_depths(shape: _Shape, call_graph: CallGraph) -> dict[FnKey, ChainDepth]:
    memo: dict[FnKey, ChainDepth] = {}
    for key in shape.order:
        if key in shape.cyclic:
            continue
        memo[key] = _extend_best_callee(key, call_graph, memo)
    return memo


# [L3] One Function's Depth From Its Callees' Memoized Depths (Smallest Callee Wins Ties)
def _extend_best_callee(
    key: FnKey, call_graph: CallGraph, memo: dict[FnKey, ChainDepth]
) -> ChainDepth:
    callees = call_graph.get(key, set())
    best: ChainDepth | None = None
    best_callee = key
    flag = False
    for callee in sorted(callee for callee in callees if callee != key):
        below = memo[callee]
        if best is None or below.depth > best.depth:
            best, best_callee, flag = below, callee, below.leaf_calls_local
        elif below.depth == best.depth:
            flag = flag or below.leaf_calls_local
    if best is None:
        return ChainDepth(0, bool(callees), False, None, ())
    return ChainDepth(best.depth + 1, flag, False, best_callee, ())


# [L2] Longest Path Length To Each Callee Of One Cycle-Free Start, Callers Before Callees
def _acyclic_lengths(
    src: FnKey, call_graph: CallGraph, rank: dict[FnKey, int]
) -> dict[FnPair, int]:
    best: dict[FnKey, int] = {src: 0}
    for current in sorted(_reachable([src], call_graph), key=lambda key: -rank[key]):
        _relax_callees(best, current, call_graph.get(current, set()))
    return {(src, dst): length for dst, length in best.items() if dst != src}


# [L3] Push One Function's Distance Onto Its Callees When It Lengthens Their Longest Path
def _relax_callees(best: dict[FnKey, int], current: FnKey, callees: set[FnKey]) -> None:
    for callee in callees:
        if callee != current and best[current] + 1 > best.get(callee, 0):
            best[callee] = best[current] + 1


# [L3] Longest Simple Paths From One Start Through A Cyclic Graph (Pruned Walk Under A Step Budget)
def _path_walk_lengths(src: FnKey, call_graph: CallGraph) -> tuple[dict[FnPair, int], bool]:
    dist: dict[FnPair, int] = {}
    # Sorted: set order follows PYTHONHASHSEED, and the prune makes the result order-dependent.
    stack = [
        PathFrame(src, dst, 1, frozenset({src, dst}))
        for dst in sorted(call_graph.get(src, set()))
        if dst != src
    ]
    steps = 0
    while stack:
        steps += 1
        if steps > WALK_STEP_BUDGET:
            return dist, False
        _, current, length, visited = stack.pop()
        dist[(src, current)] = max(length, dist.get((src, current), 0))
        stack.extend(
            PathFrame(src, nxt, length + 1, visited | {nxt})
            for nxt in sorted(call_graph.get(current, set()))
            if nxt not in visited and length + 1 > dist.get((src, nxt), 0)
        )
    return dist, True


# [L3] Original Simple-Path Walk Under A Step Budget; Exhaustion Marks The Depth Unknown
def _budgeted_walk(start: FnKey, call_graph: CallGraph) -> ChainDepth:
    best: tuple[FnKey, ...] = (start,)
    flag = bool(call_graph.get(start, set()))
    stack: list[tuple[FnKey, ...]] = [best]
    steps = 0
    while stack:
        steps += 1
        if steps > WALK_STEP_BUDGET:
            return ChainDepth(len(best) - 1, flag, True, None, best)
        path = stack.pop()
        callees = call_graph.get(path[-1], set())
        if len(path) > len(best):
            best, flag = path, bool(callees)
        elif len(path) == len(best) and callees:
            flag = True
        stack.extend(
            path + (callee,) for callee in sorted(callees, reverse=True) if callee not in path
        )
    return ChainDepth(len(best) - 1, flag, False, None, best)


# [L3] Every Function Reachable From The Starts, The Starts Included
def _reachable(starts: list[FnKey], call_graph: CallGraph) -> list[FnKey]:
    seen: set[FnKey] = set(starts)
    pending = list(starts)
    while pending:
        fresh = [callee for callee in call_graph.get(pending.pop(), ()) if callee not in seen]
        seen.update(fresh)
        pending.extend(fresh)
    return sorted(seen)
