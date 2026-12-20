"""Tighten-only primitives (R7): hooks keep the stricter of the pushed and the on-disk config."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from typing import cast

from topdown.core.config import TopdownConfig
from topdown.core.hook_config import BlockOn, HookConfig
from topdown.core.models import Violation

HOOK_BUDGET_FLOOR_MS = 500
BLOCK_ON_RANK = {"new": 0, "touched": 1, "all": 2}

FindingKey = tuple[str, str | None, int, str]


# Stricter Hook: Blockier block_on, Larger Budget (At Least The Floor), Log On If Either
# Logs
def stricter_hook(base: HookConfig, current: HookConfig) -> HookConfig:
    block_on = max(base.block_on, current.block_on, key=lambda mode: BLOCK_ON_RANK[mode])
    budget = max(base.budget_ms, current.budget_ms, HOOK_BUDGET_FLOOR_MS)
    logging = base.log or current.log  # Why: an unapproved log = false on disk cannot switch it off
    return HookConfig(cast(BlockOn, block_on), budget, logging)


# Union Of Findings By Key: Shared Keys Keep Current, Raised To block If Either Blocks
def stricter_findings(
    current: Sequence[Violation], base: Sequence[Violation]
) -> tuple[Violation, ...]:
    unmatched: defaultdict[FindingKey, list[Violation]] = defaultdict(list)
    for entry in base:
        unmatched[_finding_key(entry)].append(entry)
    merged: list[Violation] = []
    for entry in current:
        partners = unmatched[_finding_key(entry)]
        if partners:
            merged.append(_raised(entry, partners.pop(0)))
        else:
            merged.append(entry)
    for leftovers in unmatched.values():
        merged.extend(leftovers)
    return tuple(sorted(merged, key=_output_order))


# The Current Entry, Raised To block When Either Side Blocks (Its Message And Location Stay)
def _raised(current: Violation, base: Violation) -> Violation:
    if "block" in (current.level, base.level):
        return replace(current, level="block")
    return current


# Merge Key Of A Finding: Rule, Category, Line And Symbol (Not The Path)
def _finding_key(entry: Violation) -> FindingKey:
    return (entry.rule, entry.category, entry.line, entry.symbol)


# Output Order: Line, Then Rule, Then Category (A Missing Category Sorts As Empty)
def _output_order(entry: Violation) -> tuple[int, str, str]:
    return (entry.line, entry.rule, entry.category or "")


# Whether Two Configs Set The Same Rules (Root, Notices, Overrides And [hook] Are Not Rules)
def same_rules(first: TopdownConfig, second: TopdownConfig) -> bool:
    return _rules_only(first) == _rules_only(second)


# A Config With Its Root, Notices, Overrides, Baseline And [hook] Table Cleared
def _rules_only(config: TopdownConfig) -> TopdownConfig:
    return replace(
        config, root_posix="", notices=(), overrides=(), hook=HookConfig(), baseline=None
    )
