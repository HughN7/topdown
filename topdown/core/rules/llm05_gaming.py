"""LLM-05: rule-gaming shapes (split-by-suffix function names, statements packed onto one line)."""

from __future__ import annotations

from collections.abc import Iterator

from topdown.core.models import GAMING_NAME_PATTERN, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.statements import CONDITIONAL_STATEMENT, STATEMENT, STATEMENT_SEQUENCE
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

PACKED_STATEMENTS = (
    "Multiple statements packed onto one line -> format with one statement per line."
)
INLINE_BODY = "Inline conditional body on its condition's line -> put the body on its own line."


# [L0] LLM-05/gaming-name: Functions Named Like A Mechanical Split (_part2, _helper)
def check_gaming_names(block: ParsedBlock) -> RuleOutcome:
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


# [L0] LLM-05/line-packing: Two Statements, Or An Inline Conditional Body, On One Line
def check_line_packing(block: ParsedBlock) -> RuleOutcome:
    language = block.spec.name
    statements = STATEMENT.get(language, frozenset())
    sequences = STATEMENT_SEQUENCE.get(language, frozenset())
    conditionals = CONDITIONAL_STATEMENT.get(language, frozenset())
    nodes = list(_named_nodes(block.root_node))
    packed = {
        line for node in nodes if node.type in sequences for line in _shared_lines(node, statements)
    }
    inline = {
        line
        for node in nodes
        if node.type in conditionals
        for line in _inline_body_lines(node, conditionals, block)
    }
    found = [_packing(block, line, PACKED_STATEMENTS) for line in sorted(packed)]
    found += [_packing(block, line, INLINE_BODY) for line in sorted(inline - packed)]
    return RuleOutcome(tuple(found), frozenset())


# [L1] Lines Of Inline Bodies Of One Conditional Clause (Not Braced, Not Another Clause)
def _inline_body_lines(
    clause: TreeSitterNode, conditionals: frozenset[str], block: ParsedBlock
) -> list[int]:
    condition = clause.child_by_field_name("condition")
    if condition is None:
        anchor, bodies = clause.start_point[0] + 1, list(clause.named_children)
    else:
        anchor = condition.end_point[0] + 1
        bodies = [
            child for child in clause.named_children if child.start_byte >= condition.end_byte
        ]
    return [
        body.start_point[0] + 1
        for body in bodies
        if body.type not in conditionals
        and body.type not in block.spec.comment_nodes
        and body.start_point[0] + 1 == anchor
        and not _braced(body, block.source_bytes)
    ]


# [L3] Start Lines Shared By Two Consecutive Statements Of One Sequence (Both Begin There)
def _shared_lines(container: TreeSitterNode, statements: frozenset[str]) -> list[int]:
    kids = [child for child in container.named_children if child.type in statements]
    return [
        cur.start_point[0] + 1
        for prev, cur in zip(kids, kids[1:])
        if cur.start_point[0] == prev.start_point[0]
    ]


# [L3] A Node Whose Source Opens With A Brace, So It Is A Braced Block Rather Than Inline
def _braced(node: TreeSitterNode, source: bytes) -> bool:
    return source[node.start_byte : node.start_byte + 1] == b"{"


# [L3] Every Named Node Under A Root, Depth First
def _named_nodes(root: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.named_children)


# [L3] Build A Categorised LLM-05 Packing Violation
def _packing(block: ParsedBlock, line: int, message: str) -> Violation:
    return Violation(block.file_path, line, "LLM-05", message, category="line-packing")


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(RuleSpec("LLM-05", "gaming-name"), check_gaming_names),
    PlainBlockRule(RuleSpec("LLM-05", "line-packing"), check_line_packing),
)
