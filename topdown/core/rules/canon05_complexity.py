"""CANON-05 complexity gate: CC above max_complexity is a violation only in `error` mode."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon05_flow import measure_function_complexity
from topdown.core.rules.rule_types import BlockRule

SPEC = RuleSpec("CANON-05")


# [L0] CANON-05: Cyclomatic Complexity Over max_complexity (Active Only For complexity_mode=error)
def check_complexity(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    limit = config.thresholds.max_complexity
    if not _error_mode(config):
        return RuleOutcome((), frozenset())
    found: list[Violation] = []
    for entry in (*block.top_functions, *block.member_functions):
        cc, _, _ = measure_function_complexity(entry.node, block.source_bytes, block.spec)
        if cc > limit:
            message = (
                f"'{entry.name}' has cyclomatic complexity {cc} (max {limit}) "
                "-> split branches into L3 predicates or early returns."
            )
            found.append(Violation(block.file_path, entry.start_line, "CANON-05", message))
    return RuleOutcome(tuple(found), frozenset())


# [L3] The complexity gate only fires for complexity_mode = "error"
def _error_mode(config: TopdownConfig) -> bool:
    return config.thresholds.complexity_mode == "error"


BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_complexity, _error_mode),)
