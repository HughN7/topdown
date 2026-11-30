"""Shared CST walking helpers for the Tier-1 parity rules (LLM-02/03/07 and CANON-03)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

from topdown.core.ir.headers import collect_contiguous_header_lines, directive_matches
from topdown.core.ir.nodes import node_text
from topdown.core.models import (
    FunctionEntry,
    ParsedBlock,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.roles.members import REQUIREMENT_NODES, REQUIREMENT_OWNERS
from topdown.core.rules.canon03_defaults import has_extension_default
from topdown.core.ts_node import TreeSitterNode

Confidence = Literal["structural", "review-candidate"]
NO_OUTCOME = RuleOutcome((), frozenset())
ARROW_TYPES = frozenset({"arrow_function", "function_expression"})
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


# [L0] The Functions CANON-03 Judges: Block Functions Plus Protocol And Trait Requirement Signatures
def judged_functions(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    merged = (*block_functions(block), *requirement_functions(block))
    return tuple(sorted(merged, key=lambda entry: (entry.start_line, entry.name)))


# [L2] Top-Level, Member, And Expression-Bodied Const-Arrow Entries In Source Order
def block_functions(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    known = {entry.node.start_byte for entry in (*block.top_functions, *block.member_functions)}
    extra = [entry for entry in _expression_arrows(block) if entry.node.start_byte not in known]
    merged = (*block.top_functions, *block.member_functions, *extra)
    return tuple(sorted(merged, key=lambda entry: (entry.start_line, entry.name)))


# [L1] Requirement Declarations In This File: Swift Protocol Functions, Rust Trait Signatures
def requirement_functions(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    node_types = REQUIREMENT_NODES[block.spec.name]
    if not node_types:
        return ()
    found: list[FunctionEntry] = []
    for node in iter_nodes(block.root_node):
        if node.type not in node_types or not _inside_owner(node, block.spec.name):
            continue
        if has_extension_default(block, node):
            continue
        name_node = node.child_by_field_name("name")
        if name_node is not None:
            found.append(
                FunctionEntry(
                    name=node_text(block.source_bytes, name_node),
                    node=node,
                    start_line=line_of(node),
                    end_line=node.end_point[0] + 1,
                )
            )
    return tuple(found)


# [L3] Whether A Declaration Sits Inside A Protocol Or Trait Body (Not An Extern Block)
def _inside_owner(node: TreeSitterNode, language: str) -> bool:
    owners = REQUIREMENT_OWNERS[language]
    current = node.parent
    while current is not None:
        if current.type in owners:
            return True
        current = current.parent
    return False


# [L3] Entries For `export? const name = (...) => expr` declarations the IR skips
def _expression_arrows(block: ParsedBlock) -> list[FunctionEntry]:
    if block.spec.name not in {"typescript", "tsx", "javascript"}:
        return []
    statements: list[TreeSitterNode] = []
    for top in block.root_node.named_children:
        statements.extend(top.named_children if top.type == "export_statement" else [top])
    declarators: list[TreeSitterNode] = []
    for statement in statements:
        if statement.type == "lexical_declaration":
            declarators.extend(statement.named_children)
    pairs = [
        (item, item.child_by_field_name("name"), item.child_by_field_name("value"))
        for item in declarators
    ]
    return [
        FunctionEntry(
            name=node_text(block.source_bytes, name),
            node=value,
            start_line=declarator.start_point[0] + 1,
            end_line=value.end_point[0] + 1,
            outer_start_line=(declarator.parent or declarator).start_point[0] + 1,
        )
        for declarator, name, value in pairs
        if name is not None and value is not None and value.type in ARROW_TYPES
    ]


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
    measure: int | None = None,
) -> Violation:
    return Violation(
        block.file_path,
        line,
        spec.rule,
        message,
        category=spec.category,
        confidence=confidence,
        measure=measure,
    )
