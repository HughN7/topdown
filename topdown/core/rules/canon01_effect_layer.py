"""CANON-01 effect layer: [L0] functions whose direct callers are all [L0] sit outside tier depth."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.models import DeclaredTags, FnKey, FnPair


class EffectLayer(NamedTuple):
    """Longest call paths, declared tags and the [L0] chain members they imply."""

    dist: dict[FnPair, int]
    declared: DeclaredTags
    chain: frozenset[FnKey]


# [L3] Effect Layer: [L0]-Tagged Functions Whose Direct Callers Are All Tagged [L0]
def effect_layer_of(
    fn_keys: list[FnKey], dist: dict[FnPair, int], declared: DeclaredTags
) -> EffectLayer:
    chain: set[FnKey] = set()
    for key in fn_keys:
        if declared.get(key) != 0:
            continue
        callers = [caller for (caller, dst), length in dist.items() if dst == key and length == 1]
        if all(declared.get(caller) == 0 for caller in callers):
            chain.add(key)
    return EffectLayer(dist, declared, frozenset(chain))


# [L3] Whether An [L0] Ancestor Adds No Depth Because The Effect Layer Starts Nearer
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


# [L3] Call Depth Measured From The Deepest Effect-Layer Ancestor (The Root When There Is None)
def depth_below_effect_layer(key: FnKey, layer: EffectLayer) -> int:
    depths = [0]
    for (anc, dst), length in layer.dist.items():
        if dst != key:
            continue
        through = any(
            (anc, mid) in layer.dist and (mid, key) in layer.dist
            for mid in layer.chain
            if mid not in (anc, key)
        )
        if not through:
            depths.append(length)
    return max(depths)
