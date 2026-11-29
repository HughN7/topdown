"""LLM-07: test-runner branching inside production (non-test) runtime code."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    block_functions,
    iter_nodes,
    line_of,
    violation_at,
)
from topdown.core.rules.llm07_markers import branching_message
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

SPEC = RuleSpec("LLM-07", "test-branching")


# [L0] LLM-07/test-branching Across Python, TS/JS, And Rust Runtime Functions
def check_test_branching(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if is_test_path(block.file_path, config):
        return NO_OUTCOME
    found = tuple(
        violation_at(block, line_of(node), SPEC, message=message)
        for node, message in _branching_nodes(block)
    )
    return RuleOutcome(found, frozenset())


# [L1] (node, message) For Every Branching Node In Non-test Function Bodies
def _branching_nodes(block: ParsedBlock) -> list[tuple[TreeSitterNode, str]]:
    unique: dict[tuple[int, int, str], TreeSitterNode] = {}
    for entry in block_functions(block):
        if is_test_item(block, entry):
            continue
        for node in iter_nodes(entry.node):
            unique[(node.start_byte, node.end_byte, node.type)] = node
    pairs = [(node, branching_message(block, node)) for node in unique.values()]
    return [(node, message) for node, message in pairs if message is not None]


BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_test_branching),)
