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
from topdown.core.rules.canon01_size import function_band_violations
from topdown.core.rules.canon01_tiers import check_tier_tags, compute_chain_depth
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_path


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


# [L0] CANON-01/file-lines: Module Over The Code-Line Or Function-Count Ceiling
def check_file_lines(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    found, used = module_ceiling(block, config)
    return RuleOutcome(tuple(found), used)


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


# [L1] Hard Module Ceiling: Too Many Code Lines OR Too Many Functions
def module_ceiling(
    block: ParsedBlock, config: TopdownConfig
) -> tuple[list[Violation], frozenset[int]]:
    if is_test_path(block.file_path, config):
        return [], frozenset()
    skipped = block.cfg_test_lines
    code = [
        line_no
        for line_no, text in enumerate(block.raw_lines, start=1)
        if text.strip() and line_no not in block.comment_lines
    ]
    code_lines = sum(1 for line_no in code if line_no not in skipped)
    functions = (*block.top_functions, *block.member_functions)
    fn_count = sum(1 for entry in functions if entry.start_line not in skipped)
    limits = config.thresholds
    if code_lines <= limits.max_module_code_lines and fn_count <= limits.max_module_functions:
        return [], frozenset()
    preamble = _preamble_waivers(block, code[0] if code else len(block.raw_lines) + 1)
    if preamble:
        return [], preamble
    message = (
        f"Module has {code_lines} code lines and {fn_count} functions "
        f"(max {limits.max_module_code_lines} lines / {limits.max_module_functions} functions) "
        "-> split by domain responsibility into cohesive modules."
    )
    return [Violation(block.file_path, 1, "CANON-01", message, "file-lines")], frozenset()


# [L3] Reasoned CANON-01 Waiver Lines Above The First Code Line (Bare, Wildcard Or file-lines)
def _preamble_waivers(block: ParsedBlock, first_code_line: int) -> frozenset[int]:
    return frozenset(
        line_no
        for line_no, directive in block.directives.items()
        if line_no < first_code_line
        and directive.has_reason
        and (
            directive.is_wildcard
            or "CANON-01" in directive.rules
            or "CANON-01/file-lines" in directive.rules
        )
    )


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
    BlockRule(RuleSpec("CANON-01", "file-lines"), check_file_lines),
)
