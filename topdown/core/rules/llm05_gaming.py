"""LLM-05: rule-gaming shapes (split-by-suffix function names, statements packed onto one line)."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import GAMING_NAME_PATTERN, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.rule_types import BlockRule
from topdown.core.ts_node import TreeSitterNode

STATEMENT_CONTAINERS = frozenset(
    {
        "module",
        "program",
        "source_file",
        "block",
        "statement_block",
        "function_body",
        "statements",
        "statement_list",
    }
)
CONDITIONAL_NODES = frozenset({"conditional_expression", "ternary_expression"})
PACKED_STATEMENTS = (
    "Multiple statements packed onto one line -> format with one statement per line."
)


# [L0] LLM-05/gaming-name: Functions Named Like A Mechanical Split (_part2, _helper)
def check_gaming_names(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    found = [
        Violation(
            block.file_path,
            entry.start_line,
            "LLM-05",
            f"Function '{entry.name}' looks like a rule-gaming split "
            "-> rename by domain responsibility or inline.",
            category="gaming-name",
        )
        for entry in (*block.top_functions, *block.member_functions)
        if GAMING_NAME_PATTERN.search(entry.name)
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L0] LLM-05/line-packing: Several Statements Or Inline Conditionals On One Line
def check_line_packing(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    packed = _packed_statement_lines(block.root_node)
    found = [_packing(block, line, PACKED_STATEMENTS) for line in sorted(packed)]
    for line, count in sorted(_inline_conditional_counts(block.root_node).items()):
        if count >= 2 and line not in packed:
            message = f"{count} inline conditionals packed onto one line"
            found.append(_packing(block, line, f"{message} -> split into readable statements."))
    return RuleOutcome(tuple(found), frozenset())


# [L1] Lines Holding More Than One Statement Of The Same Block
def _packed_statement_lines(root: TreeSitterNode) -> set[int]:
    packed: set[int] = set()
    stack: list[TreeSitterNode] = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type in STATEMENT_CONTAINERS:
            packed.update(_repeated_lines(_statement_lines(node)))
    return packed


# [L1] Outermost Inline Conditionals Per Line
def _inline_conditional_counts(root: TreeSitterNode) -> dict[int, int]:
    counts: dict[int, int] = {}
    stack: list[tuple[TreeSitterNode, bool]] = [(root, False)]
    while stack:
        node, inside = stack.pop()
        is_cond = node.type in CONDITIONAL_NODES
        if is_cond and not inside:
            line = node.start_point[0] + 1
            counts[line] = counts.get(line, 0) + 1
        stack.extend((child, inside or is_cond) for child in node.named_children)
    return counts


# [L3] Start Lines Of A Block's Non-Comment Statements In Order
def _statement_lines(container: TreeSitterNode) -> list[int]:
    return [
        child.start_point[0] + 1
        for child in container.named_children
        if "comment" not in child.type and child.type != "attribute_item"
    ]


# [L3] Lines Already Seen Earlier In The Same Sequence
def _repeated_lines(lines: list[int]) -> set[int]:
    return {line for idx, line in enumerate(lines) if line in lines[:idx]}


# [L3] Build A Categorised LLM-05 Packing Violation
def _packing(block: ParsedBlock, line: int, message: str) -> Violation:
    return Violation(block.file_path, line, "LLM-05", message, category="line-packing")


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(RuleSpec("LLM-05", "gaming-name"), check_gaming_names),
    BlockRule(RuleSpec("LLM-05", "line-packing"), check_line_packing),
)
