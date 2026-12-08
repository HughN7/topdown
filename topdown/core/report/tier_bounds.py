"""Valid [L0..L3] tier bounds of a ParsedBlock: a thin view over the CANON-01 tier math (pure)."""

from __future__ import annotations

from topdown.core.models import FnKey, ParsedBlock
from topdown.core.rules.canon01_tiers import (
    TierBounds,
    compute_all_pairs_longest_paths,
    compute_tier_bounds,
)

__all__ = ["TierBounds", "block_tier_bounds"]


# Tier Bounds For Every Top-Level Function Of One Block (Single Source: canon01_tiers)
def block_tier_bounds(block: ParsedBlock) -> dict[FnKey, TierBounds]:
    fn_keys = [(entry.name, entry.start_line) for entry in block.top_functions]
    dist = compute_all_pairs_longest_paths(fn_keys, block.call_graph)
    return compute_tier_bounds(
        fn_keys, dist, declared_tags=block.declared_tags, call_graph=block.call_graph
    )
