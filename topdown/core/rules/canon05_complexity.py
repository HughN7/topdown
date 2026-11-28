"""CANON-05/complexity: cyclomatic complexity over max_complexity (level comes from [rules])."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon05_flow import measure_function_complexity
from topdown.core.rules.rule_types import BlockRule

SPEC = RuleSpec("CANON-05", "complexity")


# [L0] CANON-05/complexity: Cyclomatic Complexity Over max_complexity (Level Set By [rules])
def check_complexity(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    limit = config.thresholds.max_complexity
    found: list[Violation] = []
    for entry in (*block.top_functions, *block.member_functions):
        cc, _, _ = measure_function_complexity(entry.node, block.source_bytes, block.spec)
        if cc > limit:
            message = (
                f"'{entry.name}' has cyclomatic complexity {cc} (max {limit}) "
                "-> split branches into L3 predicates or early returns."
            )
            found.append(
                Violation(block.file_path, entry.start_line, "CANON-05", message, "complexity")
            )
    return RuleOutcome(tuple(found), frozenset())


BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_complexity),)
