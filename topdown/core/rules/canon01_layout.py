"""CANON-01 top-down layout: one BlockRule per category (order, call-depth, tier-tag, ...)."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import (
    MAX_BUSINESS_DEPTH,
    FnKey,
    FunctionEntry,
    ParsedBlock,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.rules.canon01_size import file_band_violations, function_band_violations
from topdown.core.rules.canon01_tiers import check_tier_tags, compute_chain_depth
from topdown.core.rules.canon01_types import type_band_violations
from topdown.core.rules.rule_types import BlockRule


# [L0] CANON-01/order: Callee Defined Above Its Caller
def check_order(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(tuple(order_violations(block)), frozenset())


# [L0] CANON-01/call-depth: Call Chain Deeper Than L0->L1->L2 Plus One Leaf
def check_call_depth(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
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


# [L1] Callees Defined Above Their Caller
def order_violations(block: ParsedBlock) -> list[Violation]:
    lines = {(entry.name, entry.start_line): entry.start_line for entry in block.top_functions}
    found: list[Violation] = []
    for entry in block.top_functions:
        found.extend(_late_callees(block, entry, lines))
    return found


# [L1] Call Chains Deeper Than L0->L1->L2 Plus One Leaf
def depth_violations(block: ParsedBlock) -> list[Violation]:
    found: list[Violation] = []
    limit = MAX_BUSINESS_DEPTH + 1
    for entry in block.top_functions:
        depth, leaf_calls_local = compute_chain_depth(
            (entry.name, entry.start_line), block.call_graph
        )
        if depth > limit or (depth == limit and leaf_calls_local):
            message = (
                f"'{entry.name}' reaches call depth {depth} (max L0->L1->L2 + L3 leaf) "
                "-> flatten pass-through calls."
            )
            found.append(
                Violation(block.file_path, entry.start_line, "CANON-01", message, "call-depth")
            )
    return found


# [L2] One Function's Callees That Sit Above It In The File
def _late_callees(
    block: ParsedBlock, entry: FunctionEntry, lines: dict[FnKey, int]
) -> list[Violation]:
    key: FnKey = (entry.name, entry.start_line)
    return [
        _order_violation(block.file_path, entry.name, entry.start_line, callee=callee, lines=lines)
        for callee in sorted(block.call_graph.get(key, set()))
        if callee != key and lines[callee] < entry.start_line
    ]


# [L3] Message For A Callee Defined Above Its Caller
def _order_violation(
    path: str, name: str, line: int, *, callee: FnKey, lines: dict[FnKey, int]
) -> Violation:
    message = (
        f"'{name}' calls '{callee[0]}' defined above it (line {lines[callee]}) "
        f"-> move '{callee[0]}' below '{name}' for top-down order."
    )
    return Violation(path, line, "CANON-01", message, "order")


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(RuleSpec("CANON-01", "order"), check_order),
    BlockRule(RuleSpec("CANON-01", "call-depth"), check_call_depth),
    BlockRule(RuleSpec("CANON-01", "tier-tag"), check_tier_tag),
    BlockRule(RuleSpec("CANON-01", "fn-lines"), check_fn_lines),
    BlockRule(RuleSpec("CANON-01", "fn-target"), check_fn_target),
    BlockRule(RuleSpec("CANON-01", "file-target"), check_file_target),
    BlockRule(RuleSpec("CANON-01", "file-lines"), check_file_lines),
    BlockRule(RuleSpec("CANON-01", "type-lines"), check_type_lines),
    BlockRule(RuleSpec("CANON-01", "type-target"), check_type_target),
)
