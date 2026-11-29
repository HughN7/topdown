"""Iterative Tarjan SCC detection with leaf-first refactor phases (pure, string-keyed)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

Deps = dict[str, tuple[str, ...]]


class TarjanResult(NamedTuple):
    """Strongly connected components, leaf-first phases, and deterministic cycle IDs."""

    sccs: list[tuple[str, ...]]
    phases: dict[str, int]
    cycle_ids: dict[str, str | None]


@dataclass
class _Frame:
    node: str
    neighbor_idx: int = 0


@dataclass
class _State:
    indices: dict[str, int] = field(default_factory=dict)
    lowlink: dict[str, int] = field(default_factory=dict)
    on_stack: set[str] = field(default_factory=set)
    stack: list[str] = field(default_factory=list)
    calls: list[_Frame] = field(default_factory=list)
    raw_sccs: list[tuple[str, ...]] = field(default_factory=list)
    next_index: int = 0


# [L0] Compute Iterative Tarjan SCCs And Phases
def compute_tarjan_sccs(nodes: tuple[str, ...], deps: Deps) -> TarjanResult:
    node_set = frozenset(nodes)
    ordered = tuple(sorted(nodes))
    filtered: dict[str, tuple[str, ...]] = {}
    for node in ordered:
        filtered[node] = tuple(dep for dep in deps.get(node, ()) if dep in node_set and dep != node)
    state = _State()
    for start in ordered:
        if start in state.indices:
            continue
        _visit(state, start)
        while state.calls:
            _advance(filtered, state)
    sccs = sorted(state.raw_sccs)
    cycle_ids: dict[str, str | None] = {node: None for node in nodes}
    multi = [group for group in sccs if len(group) > 1]
    for number, group in enumerate(multi, start=1):
        cycle_ids.update({member: f"cycle-{number}" for member in group})
    return TarjanResult(sccs, _assign_phases(sccs, filtered), cycle_ids)


# [L2] Process One Neighbor Edge Or Finish A Node
def _advance(deps: Deps, state: _State) -> None:
    frame = state.calls[-1]
    current = frame.node
    neighbors = deps.get(current, ())
    if frame.neighbor_idx >= len(neighbors):
        _finish(state, current)
        return
    neighbor = neighbors[frame.neighbor_idx]
    frame.neighbor_idx += 1
    if neighbor not in state.indices:
        _visit(state, neighbor)
    elif neighbor in state.on_stack:
        state.lowlink[current] = min(state.lowlink[current], state.indices[neighbor])


# [L3] Finish A Node, Propagating Lowlink And Emitting A Completed SCC
def _finish(state: _State, current: str) -> None:
    state.calls.pop()
    if state.calls:
        parent = state.calls[-1].node
        state.lowlink[parent] = min(state.lowlink[parent], state.lowlink[current])
    if state.lowlink[current] != state.indices[current]:
        return
    cut = len(state.stack) - 1 - state.stack[::-1].index(current)
    members = state.stack[cut:]
    del state.stack[cut:]
    state.on_stack.difference_update(members)
    state.raw_sccs.append(tuple(sorted(members)))


# [L3] Mark A Node Visited And Push Its DFS Frame
def _visit(state: _State, node: str) -> None:
    state.indices[node] = state.next_index
    state.lowlink[node] = state.next_index
    state.next_index += 1
    state.stack.append(node)
    state.on_stack.add(node)
    state.calls.append(_Frame(node))


# [L2] Assign Leaf-First Topological Phases To SCCs
def _assign_phases(sccs: list[tuple[str, ...]], deps: Deps) -> dict[str, int]:
    node_to_scc = _scc_index(sccs)
    scc_deps: dict[int, set[int]] = {idx: set() for idx in range(len(sccs))}
    rev_deps: dict[int, list[int]] = {idx: [] for idx in range(len(sccs))}
    for src, dep in _cross_scc_edges(sccs, deps, node_to_scc):
        scc_deps[src].add(dep)
        rev_deps[dep].append(src)
    remaining = {idx: set(dep_set) for idx, dep_set in scc_deps.items()}
    phase: dict[int, int] = {}
    ready = [idx for idx, dep_set in remaining.items() if not dep_set]
    phase.update({idx: 0 for idx in ready})
    while ready:
        cur = ready.pop()
        for parent in rev_deps[cur]:
            remaining[parent].discard(cur)
        newly = [
            parent for parent in rev_deps[cur] if not remaining[parent] and parent not in phase
        ]
        for parent in newly:
            phase[parent] = 1 + max(phase[dep] for dep in scc_deps[parent])
        ready.extend(newly)
    return _phase_by_member(sccs, phase)


# [L3] Index Of The SCC Each Member Node Belongs To
def _scc_index(sccs: list[tuple[str, ...]]) -> dict[str, int]:
    node_to_scc: dict[str, int] = {}
    for idx, group in enumerate(sccs):
        for member in group:
            node_to_scc[member] = idx
    return node_to_scc


# [L3] Distinct (dependent SCC, depended-on SCC) Pairs For Every Dependency That Crosses SCCs
def _cross_scc_edges(
    sccs: list[tuple[str, ...]], deps: Deps, node_to_scc: dict[str, int]
) -> set[tuple[int, int]]:
    edges: set[tuple[int, int]] = set()
    for idx, group in enumerate(sccs):
        for member in group:
            edges.update(
                (idx, node_to_scc[dep]) for dep in deps.get(member, ()) if node_to_scc[dep] != idx
            )
    return edges


# [L3] Each Member Node's Phase, Taken From The Phase Of Its SCC
def _phase_by_member(sccs: list[tuple[str, ...]], phase: dict[int, int]) -> dict[str, int]:
    member_phase: dict[str, int] = {}
    for idx, group in enumerate(sccs):
        for member in group:
            member_phase[member] = phase[idx]
    return member_phase
