"""CANON-05/complexity: cognitive complexity over max_complexity (level comes from [rules])."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon05_flow import function_roots, measure_function_complexity
from topdown.core.rules.rule_types import BlockRule

SPEC = RuleSpec("CANON-05", "complexity")
COMPLEXITY_MESSAGE = (
    "'{name}' has cognitive complexity {cc} (max {limit}) "
    "-> split branches into small pure predicates, use early returns, and flatten nesting."
)


# CANON-05/complexity: Cognitive Complexity Over max_complexity (Level Set By [rules])
def check_complexity(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    limit = config.thresholds.max_complexity
    found: list[Violation] = []
    for entry in function_roots(block):
        cc, _, _ = measure_function_complexity(entry.node, block.source_bytes, block.spec)
        if cc > limit:
            message = COMPLEXITY_MESSAGE.format(name=entry.name, cc=cc, limit=limit)
            found.append(
                Violation(
                    block.file_path,
                    entry.start_line,
                    "CANON-05",
                    message,
                    "complexity",
                    measure=cc,
                )
            )
    return RuleOutcome(tuple(found), frozenset())


BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_complexity),)
