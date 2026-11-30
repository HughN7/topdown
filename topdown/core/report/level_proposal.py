"""Brownfield level proposals: which rule keys start at warn or off, from scan density (pure)."""

from __future__ import annotations

from collections.abc import Mapping

from topdown.core.config_order import DEFAULT_ORDER, OrderDirection
from topdown.core.rule_table import ROWS_BY_KEY, default_level
from topdown.core.rules.canon01_order import OrderTally

PROPOSAL_DENSITY_PER_KLOC = 5.0
UNLINKED_TODO_KEY = "LLM-06/unlinked-todo"
# Governed only by the tier-tag choice itself: the new-only hook keeps brownfield from flooding
TIER_TAG_KEY = "CANON-01/tier-tag"
ORDER_MIN_EDGES = 10
CALLEES_FIRST_MIN_SHARE = 0.6


# [L0] Proposed Level Per Rule Key For An Existing Repo: Dense Block Rules Warn, TODOs Off
def propose_levels(
    counts: Mapping[str, int], kloc: float, *, has_plain_todos: bool
) -> dict[str, str]:
    proposed = {
        key: "warn"
        for key, count in counts.items()
        if key != TIER_TAG_KEY and is_dense_block(key, count, kloc)
    }
    if has_plain_todos:
        proposed[UNLINKED_TODO_KEY] = "off"
    return proposed


# [L1] True When A Block-Default Table Key Has Findings Per kloc Above The Proposal Density
def is_dense_block(key: str, count: int, kloc: float) -> bool:
    row = ROWS_BY_KEY.get(key)
    if row is None or default_level(key) != "block":
        return False
    return findings_per_kloc(count, kloc) > PROPOSAL_DENSITY_PER_KLOC


# [L2] Findings Per Thousand Code Lines (0.0 When The Scan Saw No Code Lines)
def findings_per_kloc(count: int, kloc: float) -> float:
    return count / kloc if kloc > 0 else 0.0


# [L0] Proposed Order Direction: Callees-First Only On Enough Edges With A Clear Majority Above
def propose_order(tally: OrderTally) -> OrderDirection:
    total = tally.callee_below + tally.callee_above
    if total >= ORDER_MIN_EDGES and tally.callee_above / total >= CALLEES_FIRST_MIN_SHARE:
        return "callees-first"
    return DEFAULT_ORDER
