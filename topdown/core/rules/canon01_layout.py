"""CANON-01 top-down layout: one BlockRule per category (order, call-depth, tier-tag, ...)."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.graph.tarjan import compute_tarjan_sccs
from topdown.core.models import (
    MAX_BUSINESS_DEPTH,
    FnKey,
    ParsedBlock,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.rules.canon01_order import order_violations
from topdown.core.rules.canon01_size import file_band_violations, function_band_violations
from topdown.core.rules.canon01_tiers import check_tier_tags, compute_chain_depth
from topdown.core.rules.canon01_types import type_band_violations
from topdown.core.rules.rule_types import BlockRule, PlainBlockRule


# [L0] CANON-01/order: Callee Defined Above Its Caller
def check_order(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(tuple(order_violations(block, config)), frozenset())


# [L0] CANON-01/call-depth: Call Chain Deeper Than L0->L1->L2 Plus One Leaf
def check_call_depth(block: ParsedBlock) -> RuleOutcome:
    return RuleOutcome(tuple(depth_violations(block)), frozenset())


# [L0] CANON-01/tier-tag: Tier Tag Missing, Out Of Range, Contradictory Or Repeated
def check_tier_tag(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(tuple(check_tier_tags(block, config)), frozenset())


# [L0] CANON-01/fn-lines: Function Body Code Lines Over The function_lines Max
def check_fn_lines(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(_band_findings(block, config, "fn-lines"), frozenset())


# [L0] CANON-01/fn-target: Function Body Code Lines Over The function_lines Target (Warn)
def check_fn_target(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(_band_findings(block, config, "fn-target"), frozenset())


# [L1] One Category Of The Function Band Findings (each key toggles and waives on its own)
def _band_findings(
    block: ParsedBlock, config: TopdownConfig, category: str
) -> tuple[Violation, ...]:
    return tuple(
        entry for entry in function_band_violations(block, config) if entry.category == category
    )


# [L0] CANON-01/file-lines: Module Code Lines Over The file_lines Max (Warn)
def check_file_lines(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return _file_band_outcome(block, config, "file-lines")


# [L0] CANON-01/file-target: Module Code Lines Over The file_lines Target (Warn, Never Promoted)
def check_file_target(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return _file_band_outcome(block, config, "file-target")


# [L1] One Category Of The File Band Outcome; Its Waivers Ride Along With The Finding
def _file_band_outcome(block: ParsedBlock, config: TopdownConfig, category: str) -> RuleOutcome:
    found, used = file_band_violations(block, config)
    return RuleOutcome(tuple(entry for entry in found if entry.category == category), used)


# [L0] CANON-01/type-lines: Type Code Lines Over The type_lines Max (Block)
def check_type_lines(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(_type_findings(block, config, "type-lines"), frozenset())


# [L0] CANON-01/type-target: Type Code Lines Over The type_lines Target (Warn, Never Promoted)
def check_type_target(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(_type_findings(block, config, "type-target"), frozenset())


# [L1] One Category Of The Type Band Findings (each key toggles and waives on its own)
def _type_findings(
    block: ParsedBlock, config: TopdownConfig, category: str
) -> tuple[Violation, ...]:
    return tuple(
        entry for entry in type_band_violations(block, config) if entry.category == category
    )


# [L1] Call Chains Deeper Than L0->L1->L2 Plus One Leaf; Mutual-Recursion Cycles Are Exempt
def depth_violations(block: ParsedBlock) -> list[Violation]:
    found: list[Violation] = []
    limit = MAX_BUSINESS_DEPTH + 1
    recursive = frozenset().union(*mutual_recursion_groups(block))
    for entry in block.top_functions:
        key: FnKey = (entry.name, entry.start_line)
        if key in recursive:
            continue
        depth, leaf_calls_local = compute_chain_depth(key, block.call_graph)
        if depth > limit or (depth == limit and leaf_calls_local):
            message = (
                f"'{entry.name}' reaches call depth {depth} (max L0->L1->L2 + L3 leaf) "
                "-> flatten pass-through calls."
            )
            found.append(
                Violation(block.file_path, entry.start_line, "CANON-01", message, "call-depth")
            )
    return found


# [L2] Mutual-Recursion Cycles: Each Strongly Connected Component Of Two Or More Functions
def mutual_recursion_groups(block: ParsedBlock) -> tuple[frozenset[FnKey], ...]:
    keys: list[FnKey] = [(entry.name, entry.start_line) for entry in block.top_functions]
    index_text = {key: str(position) for position, key in enumerate(keys)}
    key_of_text = {text: key for key, text in index_text.items()}
    deps: dict[str, tuple[str, ...]] = {}
    for key in keys:
        callees = block.call_graph.get(key, set())
        deps[index_text[key]] = tuple(
            index_text[callee] for callee in callees if callee in index_text
        )
    tarjan = compute_tarjan_sccs(tuple(index_text.values()), deps)
    cycles: list[frozenset[FnKey]] = []
    for group in tarjan.sccs:
        if len(group) > 1:
            cycles.append(frozenset(key_of_text[text] for text in group))
    return tuple(cycles)


BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    BlockRule(RuleSpec("CANON-01", "order"), check_order),
    PlainBlockRule(RuleSpec("CANON-01", "call-depth"), check_call_depth),
    BlockRule(RuleSpec("CANON-01", "tier-tag"), check_tier_tag),
    BlockRule(RuleSpec("CANON-01", "fn-lines"), check_fn_lines),
    BlockRule(RuleSpec("CANON-01", "fn-target"), check_fn_target),
    BlockRule(RuleSpec("CANON-01", "file-target"), check_file_target),
    BlockRule(RuleSpec("CANON-01", "file-lines"), check_file_lines),
    BlockRule(RuleSpec("CANON-01", "type-lines"), check_type_lines),
    BlockRule(RuleSpec("CANON-01", "type-target"), check_type_target),
)
