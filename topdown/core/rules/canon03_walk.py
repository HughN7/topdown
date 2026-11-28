"""Shared CST walking helpers for the Tier-1 parity rules (LLM-02/03/07 and CANON-03)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

from topdown.core.ir.headers import collect_contiguous_header_lines, directive_matches
from topdown.core.ir.nodes import node_text
from topdown.core.models import (
    TEST_PATH_PATTERN,
    FunctionEntry,
    ParsedBlock,
    RuleOutcome,
    RuleSpec,
    TreeSitterNode,
    Violation,
)

Confidence = Literal["structural", "review-candidate"]
NO_OUTCOME = RuleOutcome((), frozenset())
WRAPPER_TYPES = frozenset({"decorated_definition", "export_statement"})
FUNCTION_LIKE = frozenset(
    {
        "function_definition",
        "function_declaration",
        "function_expression",
        "function",
        "generator_function",
        "generator_function_declaration",
        "arrow_function",
        "method_definition",
        "function_item",
        "closure_expression",
        "method_declaration",
        "func_literal",
        "lambda_expression",
    }
)


# [L0] Outcome From Scope-Level Violations After Self-Applying Header Waivers
def scoped_outcome(
    block: ParsedBlock,
    scoped: list[tuple[TreeSitterNode, Violation]],
) -> RuleOutcome:
    kept: list[Violation] = []
    used: set[int] = set()
    for node, found in scoped:
        waived = scope_waiver_line(block, node, rule=found.rule, category=found.category or "")
        if waived is None:
            kept.append(found)
        else:
            used.add(waived)
    return RuleOutcome(tuple(kept), frozenset(used))


# [L2] Directive Line That Waives A Non-Function Scope (class, struct, interface), Else None
def scope_waiver_line(
    block: ParsedBlock, node: TreeSitterNode, *, rule: str, category: str
) -> int | None:
    start = node.start_point[0] + 1
    parent = node.parent
    outer = (
        parent.start_point[0] + 1 if parent is not None and parent.type in WRAPPER_TYPES else start
    )
    header = collect_contiguous_header_lines(
        block.raw_lines,
        outer,
        prev_end_line=0,
        comment_lines=block.comment_lines,
        lang_name=block.spec.name,
    )
    for line in sorted(header | set(range(outer, start + 1))):
        directive = block.directives.get(line)
        if directive is not None and directive_matches(rule, category, directive):
            return line
    return None


# [L3] Top-Level And Member Function Entries In Source Order
def block_functions(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    merged = (*block.top_functions, *block.member_functions)
    return tuple(sorted(merged, key=lambda entry: (entry.start_line, entry.name)))


# [L3] Pre-Order Iteration Over A Node And Its Named Descendants
def iter_nodes(root: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack: list[TreeSitterNode] = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.named_children))


# [L3] Source Text Of A Node
def text_of(block: ParsedBlock, node: TreeSitterNode) -> str:
    return node_text(block.source_bytes, node)


# [L3] One-Based Start Line Of A Node
def line_of(node: TreeSitterNode) -> int:
    return node.start_point[0] + 1


# [L3] True When The File Path Is A Test File
def is_test_path(block: ParsedBlock) -> bool:
    return TEST_PATH_PATTERN.search(block.file_path) is not None


# [L3] Named Children Without Comment Nodes
def code_children(block: ParsedBlock, node: TreeSitterNode) -> list[TreeSitterNode]:
    return [child for child in node.named_children if child.type not in block.spec.comment_nodes]


# [L3] Build A Violation Anchored At A Line
def violation_at(
    block: ParsedBlock,
    line: int,
    spec: RuleSpec,
    *,
    message: str,
    confidence: Confidence = "structural",
) -> Violation:
    return Violation(
        block.file_path, line, spec.rule, message, category=spec.category, confidence=confidence
    )
