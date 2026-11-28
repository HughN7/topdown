"""Valid [L0..L3] tier bounds derived from a ParsedBlock call graph (pure, zero I/O)."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.models import CallGraph, DeclaredTags, FnKey, FnPair, ParsedBlock


class TierBounds(NamedTuple):
    """Computed call-graph depth, height, and valid [L0..L3] tier bounds."""

    d_max: int
    height: int
    is_adapter: bool
    valid_tiers: tuple[str, ...]


class PathFrame(NamedTuple):
    """DFS frame for all-pairs longest call-path search."""

    src: FnKey
    current: FnKey
    length: int
    visited: frozenset[FnKey]


# [L1] Tier Bounds For Every Top-Level Function Of One Block
def block_tier_bounds(block: ParsedBlock) -> dict[FnKey, TierBounds]:
    fn_keys = [(entry.name, entry.start_line) for entry in block.top_functions]
    dist = _longest_paths(fn_keys, block.call_graph)
    return _compute_bounds(fn_keys, dist, block.declared_tags)


# [L2] Compute Valid Tier Bounds
def _compute_bounds(
    fn_keys: list[FnKey], dist: dict[FnPair, int], declared_tags: DeclaredTags
) -> dict[FnKey, TierBounds]:
    d_max = {
        key: max((n for (_, dst), n in dist.items() if dst == key), default=0) for key in fn_keys
    }
    height = {
        key: max((n for (src, _), n in dist.items() if src == key), default=0) for key in fn_keys
    }
    adapters = _l0_adapters(fn_keys, dist, d_max, height, declared_tags)
    bounds: dict[FnKey, TierBounds] = {}
    for key in fn_keys:
        is_adapter = key in adapters
        lower = _lower_bound(key, dist, d_max[key], is_adapter, declared_tags)
        upper = _upper_bound(key, dist, 3 - height[key], adapters, declared_tags)
        tiers = tuple(f"L{tier}" for tier in range(4) if lower <= tier <= upper)
        bounds[key] = TierBounds(d_max[key], height[key], is_adapter, tiers)
    return bounds


# [L3] Functions That Are Pure L0 Adapters (single caller chain from untagged/L0 roots)
def _l0_adapters(
    fn_keys: list[FnKey],
    dist: dict[FnPair, int],
    d_max: dict[FnKey, int],
    height: dict[FnKey, int],
    declared_tags: DeclaredTags,
) -> set[FnKey]:
    return {
        key
        for key in fn_keys
        if height[key] == 0
        and d_max[key] == 1
        and all(
            d_max[caller] == 0 and declared_tags.get(caller) in {0, None}
            for (caller, dst), length in dist.items()
            if dst == key and length == 1
        )
    }


# [L3] Lower Tier Bound From Depth And Tagged Ancestors
def _lower_bound(
    key: FnKey, dist: dict[FnPair, int], depth: int, is_adapter: bool, declared_tags: DeclaredTags
) -> int:
    base = 0 if is_adapter else depth
    ancestors = [
        (declared_tags[anc] or 0) + length
        for (anc, dst), length in dist.items()
        if dst == key
        and declared_tags.get(anc) is not None
        and not (length == 1 and declared_tags[anc] == 0 and is_adapter)
    ]
    return max([base, *ancestors])


# [L3] Upper Tier Bound From Height And Tagged Descendants
def _upper_bound(
    key: FnKey,
    dist: dict[FnPair, int],
    base: int,
    adapters: set[FnKey],
    declared_tags: DeclaredTags,
) -> int:
    descendants = [
        0
        if (length == 1 and declared_tags[desc] == 0 and desc in adapters)
        else ((declared_tags[desc] or 0) - length)
        for (src, desc), length in dist.items()
        if src == key and declared_tags.get(desc) is not None
    ]
    return min([base, *descendants])


# [L3] All-Pairs Longest Simple Call Paths
def _longest_paths(fn_keys: list[FnKey], call_graph: CallGraph) -> dict[FnPair, int]:
    dist: dict[FnPair, int] = {}
    stack = [
        PathFrame(src, dst, 1, frozenset({src, dst}))
        for src in fn_keys
        for dst in call_graph.get(src, set())
        if dst != src
    ]
    while stack:
        src, current, length, visited = stack.pop()
        if length > dist.get((src, current), 0):
            dist[(src, current)] = length
        stack.extend(
            PathFrame(src, nxt, length + 1, visited | {nxt})
            for nxt in call_graph.get(current, set())
            if nxt not in visited and length + 1 > dist.get((src, nxt), 0)
        )
    return dist
