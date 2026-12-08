"""CANON-01 effect layer: [L0] under all-[L0] callers sits outside tier depth."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.models import CallGraph, DeclaredTags, FnKey, FnPair


class EffectLayer(NamedTuple):
    """Longest call paths, declared tags and the [L0] chain members they imply."""

    dist: dict[FnPair, int]
    declared: DeclaredTags
    chain: frozenset[FnKey]


# Effect Layer: [entry]/[L0]-Tagged Functions Whose Callers Are All In The Effect Layer
def effect_layer_of(
    fn_keys: list[FnKey],
    dist: dict[FnPair, int],
    declared: DeclaredTags,
    call_graph: CallGraph | None = None,
) -> EffectLayer:
    direct_callers = direct_callers_map(fn_keys, dist, call_graph)
    chain = {key for key in fn_keys if declared.get(key) == 0}
    while True:
        dropped = {key for key in chain if not direct_callers[key].issubset(chain)}
        if not dropped:
            break
        chain -= dropped
    return EffectLayer(dist, declared, frozenset(chain))


# Direct Non-Self Callers Within `fn_keys` (From `call_graph`, Or `dist == 1` Fallback)
def direct_callers_map(
    fn_keys: list[FnKey], dist: dict[FnPair, int], call_graph: CallGraph | None = None
) -> dict[FnKey, set[FnKey]]:
    if call_graph is not None:
        return _call_graph_direct_callers(fn_keys, call_graph)
    callers: dict[FnKey, set[FnKey]] = {key: set() for key in fn_keys}
    for (caller, dst), length in dist.items():
        if length == 1 and caller != dst and dst in callers:
            callers[dst].add(caller)
    return callers


# Direct Callers Within `fn_keys` Extracted From An Explicit Call Graph
def _call_graph_direct_callers(
    fn_keys: list[FnKey], call_graph: CallGraph
) -> dict[FnKey, set[FnKey]]:
    callers: dict[FnKey, set[FnKey]] = {key: set() for key in fn_keys}
    key_set = set(fn_keys)
    for src in fn_keys:
        for dst in (set(call_graph.get(src, ())) & key_set) - {src}:
            callers[dst].add(src)
    return callers


# Whether An [L0] Ancestor Adds No Depth Because The Effect Layer Starts Nearer
def is_effect_shadowed(anc: FnKey, key: FnKey, layer: EffectLayer) -> bool:
    if layer.declared.get(anc) != 0:
        return False
    if key in layer.chain:
        return True
    return any(
        (anc, mid) in layer.dist and (mid, key) in layer.dist
        for mid in layer.chain
        if mid not in (anc, key)
    )


# Call Depth Measured From The Deepest Effect-Layer Ancestor (The Root When There Is None)
def depth_below_effect_layer(key: FnKey, layer: EffectLayer) -> int:
    depths = [0]
    for (anc, dst), length in layer.dist.items():
        if dst != key:
            continue
        through = any(
            (anc, mid) in layer.dist
            and (mid, key) in layer.dist
            and layer.dist[(mid, key)] < length
            for mid in layer.chain
            if mid not in (anc, key)
        )
        if not through:
            depths.append(length)
    return max(depths)
