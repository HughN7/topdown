"""CANON-01 tier-signpost math: longest call paths, valid tier bounds, and tag violations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.models import (
    CallGraph,
    DeclaredTags,
    FnKey,
    FnPair,
    FunctionEntry,
    ParsedBlock,
    Violation,
)
from topdown.core.rules.canon01_chains import (
    chain_depths,
    compute_all_pairs_longest_paths,
    full_chain,
)
from topdown.core.rules.canon01_effect_layer import (
    EffectLayer,
    depth_below_effect_layer,
    direct_callers_map,
    effect_layer_of,
    is_effect_shadowed,
)
from topdown.core.rules.canon01_member_graph import member_tier_graphs

RANGE_MESSAGE = (
    "'{name}' is tagged [entry] outside the outer layer "
    "(depth {depth}, height {height}) -> move to entry layer or remove [entry]."
)
CEILING_MESSAGE = (
    "'{name}' is tagged [entry] in a call chain exceeding the 4-tier ceiling "
    "(depth {depth}, height {height}) -> flatten call depth."
)
_ALL_TIERS = ("L0", "L1", "L2", "L3")  # what "no tier is ruled out" looks like


class TierBounds(NamedTuple):
    """Call-depth bounds and the tiers a function may legally declare."""

    d_max: int
    height: int
    lb_0: int
    ub_0: int
    is_adapter: bool
    valid_tiers: list[str]
    unknown: bool = False  # the call paths here were too tangled to measure; bounds are not claims


class TierContext(NamedTuple):
    """Everything the per-function [entry] tag check needs, computed once per block."""

    file_path: str
    call_graph: CallGraph
    declared_tags: DeclaredTags
    dist_map: dict[FnPair, int]
    bounds_map: dict[FnKey, TierBounds]
    effect_layer: EffectLayer


# Tag Violations (Outside Outer Layer Or Exceeding Call-Depth Ceiling)
def check_tier_tags(block: ParsedBlock) -> list[Violation]:
    found = _graph_tier_violations(block, block.top_functions, block.call_graph)
    for graph in member_tier_graphs(block):
        found.extend(_graph_tier_violations(block, graph.members, graph.call_graph))
    return found


# Entry-Tag Violations Within One Call Graph (Free Functions Or One Type's Members)
def _graph_tier_violations(
    block: ParsedBlock, functions: Sequence[FunctionEntry], call_graph: CallGraph
) -> list[Violation]:
    keys: list[FnKey] = [(entry.name, entry.start_line) for entry in functions]
    dist_map = compute_all_pairs_longest_paths(keys, call_graph)
    bounds_map = compute_tier_bounds(
        keys, dist_map, declared_tags=block.declared_tags, call_graph=call_graph
    )
    layer = effect_layer_of(keys, dist_map, block.declared_tags, call_graph)
    ctx = TierContext(block.file_path, call_graph, block.declared_tags, dist_map, bounds_map, layer)
    found = (_entry_violation(entry, ctx) for entry in functions)
    return [violation for violation in found if violation is not None]


# One Function's [entry] Verdict (Untagged Functions Emit No Finding)
def _entry_violation(entry: FunctionEntry, ctx: TierContext) -> Violation | None:
    key: FnKey = (entry.name, entry.start_line)
    if ctx.declared_tags.get(key) != 0:
        return None
    bounds = ctx.bounds_map[key]
    if bounds.lb_0 > 0 or bounds.ub_0 < 0:
        message = _range_message(entry.name, bounds)
        return Violation(ctx.file_path, entry.start_line, "CANON-01", message, "tier-tag")
    return None


# Valid Tier Ranges For Every Function Given Declared Tags Elsewhere
def compute_tier_bounds(
    fn_keys: list[FnKey],
    dist: dict[FnPair, int],
    *,
    declared_tags: DeclaredTags,
    call_graph: CallGraph | None = None,
) -> dict[FnKey, TierBounds]:
    d_max: dict[FnKey, int] = {}
    height: dict[FnKey, int] = {}
    for key in fn_keys:
        d_max[key] = max((distance for (_, dst), distance in dist.items() if dst == key), default=0)
        height[key] = max(
            (distance for (src, _), distance in dist.items() if src == key), default=0
        )
    direct_callers = direct_callers_map(fn_keys, dist, call_graph)
    layer = effect_layer_of(fn_keys, dist, declared_tags, call_graph)
    adapters: set[FnKey] = set()
    for key in fn_keys:
        if height[key] != 0 or d_max[key] != 1:
            continue
        if all(
            d_max[caller] == 0 and declared_tags.get(caller) == 0 for caller in direct_callers[key]
        ):
            adapters.add(key)
    unmeasured = getattr(dist, "unknown", frozenset())
    bounds: dict[FnKey, TierBounds] = {}
    for key in fn_keys:
        if key in unmeasured:  # Why: a tier range from partial paths would be a false claim
            bounds[key] = TierBounds(
                d_max[key], height[key], 0, 3, False, list(_ALL_TIERS), unknown=True
            )
            continue
        is_adapter = key in adapters
        lb_0 = 0 if is_adapter or key in layer.chain else depth_below_effect_layer(key, layer)
        ub_0 = 3 - height[key]
        lower = _ancestor_lower_bounds(key, dist, declared_tags, is_adapter=is_adapter, layer=layer)
        upper = _descendant_upper_bounds(key, dist, declared_tags, adapters=adapters, layer=layer)
        lb, ub = max([lb_0, *lower]), min([ub_0, *upper])
        valid = [f"L{tier}" for tier in range(4) if lb <= tier <= ub]
        bounds[key] = TierBounds(d_max[key], height[key], lb_0, ub_0, is_adapter, valid)
    return bounds


# Message For An [entry] Tag Outside The Valid Outer-Layer Range Or Exceeding Ceiling
def _range_message(name: str, bounds: TierBounds) -> str:
    if bounds.lb_0 <= bounds.ub_0:
        return RANGE_MESSAGE.format(name=name, depth=bounds.d_max, height=bounds.height)
    return CEILING_MESSAGE.format(name=name, depth=bounds.d_max, height=bounds.height)


# Deepest Local Call Chain From One Function (And Whether Its End Calls Locally)
def compute_chain_depth(start_key: FnKey, call_graph: CallGraph) -> tuple[int, bool]:
    found = chain_depths([start_key], call_graph)[start_key]
    return found.depth, found.leaf_calls_local


# Longest Simple Call Path From One Function (Callees In Sorted Order; Strictly Longer Wins)
def deepest_chain(start_key: FnKey, call_graph: CallGraph) -> tuple[FnKey, ...]:
    return full_chain(start_key, chain_depths([start_key], call_graph))


# Minimum Tier Implied By Tagged Ancestors
def _ancestor_lower_bounds(
    key: FnKey,
    dist: dict[FnPair, int],
    declared: DeclaredTags,
    *,
    is_adapter: bool,
    layer: EffectLayer,
) -> list[int]:
    return [
        (declared[anc] or 0) + distance
        for (anc, dst), distance in dist.items()
        if dst == key
        and declared.get(anc) is not None
        and not (distance == 1 and declared[anc] == 0 and is_adapter)
        and not is_effect_shadowed(anc, key, layer)
    ]


# Maximum Tier Implied By Tagged Descendants
def _descendant_upper_bounds(
    key: FnKey,
    dist: dict[FnPair, int],
    declared: DeclaredTags,
    *,
    adapters: set[FnKey],
    layer: EffectLayer,
) -> list[int]:
    return [
        0
        if (distance == 1 and declared[desc] == 0 and desc in adapters)
        else (declared[desc] or 0) - distance
        for (src, desc), distance in dist.items()
        if src == key
        and declared.get(desc) is not None
        and (desc in adapters or not is_effect_shadowed(key, desc, layer))
    ]
