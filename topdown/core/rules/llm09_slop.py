"""LLM-09: high-signal slop (vague names, restating comments, constant dead branches)."""

from __future__ import annotations

import re

from topdown.core.ir.comments import IGNORE_PATTERN, TIER_TAG_PATTERN
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.guards import GUARD_SHAPES, GuardShape
from topdown.core.rules.canon03_walk import (
    block_functions,
    iter_nodes,
    line_of,
    text_of,
    violation_at,
)
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

VAGUE_NAME_SPEC = RuleSpec("LLM-09", "vague-name")
RESTATING_SPEC = RuleSpec("LLM-09", "restating-comment")
DEAD_BRANCH_SPEC = RuleSpec("LLM-09", "dead-branch")

VAGUE_FN_NAMES = frozenset(
    {
        "do_stuff",
        "do_thing",
        "do_things",
        "handle_stuff",
        "handle_thing",
        "process_stuff",
        "process_thing",
        "process_data",
        "handle_data",
        "run_helper",
        "do_work",
        "helper",
        "misc",
        "temp_fn",
        "tmp_fn",
    }
)
STOP_WORDS = frozenset({"the", "a", "an", "to", "of", "for", "this", "that"})
RETURN_NODES = frozenset({"return_statement", "return_expression"})
BOOL_LITERAL_NODES = frozenset({"boolean_literal", "boolean"})
ZERO_LITERAL_NODES = frozenset({"integer", "number", "number_literal"})
ZERO_CONDITION_LANGS = frozenset({"python", "typescript", "tsx", "javascript", "c"})
SKIP_COMMENT_PATTERN = re.compile(
    r"(?:\b(?:todo|fixme|note|hack|xxx|safety)\b"
    r"|\b(?:noqa|pylint|mypy|eslint|pragma|nolint|clippy)\b"
    r"|\b(?:type|ruff|fmt|ts)\s*:|@ts-|allow\(|cfg\(|---|===|###|\*\*\*)",
    re.IGNORECASE,
)
PROSE_PUNCTUATION_PATTERN = re.compile(r"[:;?=()\[\]\"'`]|->|=>")
CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])|([A-Z]+)([A-Z][a-z])")
WORD_PATTERN = re.compile(r"[A-Za-z0-9]+")
COMMENT_PREFIX = re.compile(r"^\s*(?:#|//)\s*")
DOC_OR_SHEBANG_PREFIX = re.compile(r"^\s*(?:#!|///|//!)")


# LLM-09/vague-name: Functions Whose Normalized Name Is A Placeholder Slop Label
def check_vague_fn_names(block: ParsedBlock) -> RuleOutcome:
    found = [
        violation_at(
            block,
            entry.start_line,
            VAGUE_NAME_SPEC,
            message=(
                f"Vague function name '{entry.name}' -> rename it for what it actually does "
                "in this domain."
            ),
        )
        for entry in block_functions(block)
        if CAMEL_BOUNDARY.sub(r"\1\3_\2\4", entry.name.lstrip("_")).lower() in VAGUE_FN_NAMES
    ]
    return RuleOutcome(tuple(found), frozenset())


# LLM-09/restating-comment: Isolated Line Comment Repeating Only Its Target's Words
def check_restating_comments(block: ParsedBlock) -> RuleOutcome:
    targets = _restating_target_lines(block)
    if not targets:
        return RuleOutcome((), frozenset())
    found = [
        hit
        for node in iter_nodes(block.root_node)
        if node.type in block.spec.comment_nodes
        and (hit := _restating_violation(block, node, targets)) is not None
    ]
    return RuleOutcome(tuple(found), frozenset())


# LLM-09/dead-branch: Constant False Branches Or Unpaired Constant True Branches
def check_dead_branches(block: ParsedBlock) -> RuleOutcome:
    shape = GUARD_SHAPES.get(block.spec.name)
    if shape is None:
        return RuleOutcome((), frozenset())
    found = [
        hit
        for node in iter_nodes(block.root_node)
        if node.type in shape.if_nodes
        and (hit := _dead_branch_violation(block, node, shape)) is not None
    ]
    return RuleOutcome(tuple(found), frozenset())


# One-Based Start Lines Of Functions, Methods, And Return Statements In A Block
def _restating_target_lines(block: ParsedBlock) -> frozenset[int]:
    lines = {entry.start_line for entry in block_functions(block)}
    is_swift = block.spec.name == "swift"
    for node in iter_nodes(block.root_node):
        if node.type in RETURN_NODES:
            lines.add(line_of(node))
            continue
        if not is_swift or node.type != "control_transfer_statement":
            continue
        if text_of(block, node).lstrip().startswith("return"):
            lines.add(line_of(node))
    return frozenset(lines)


# Violation When One Comment Line Merely Echoes The Target Line Immediately Below It
def _restating_violation(
    block: ParsedBlock, node: TreeSitterNode, targets: frozenset[int]
) -> Violation | None:
    if node.start_point[0] != node.end_point[0]:
        return None
    line_no = line_of(node)
    if line_no not in block.comment_lines or (line_no + 1) not in targets:
        return None
    # Skip prose blocks where adjacent lines are also standalone comments.
    if (line_no - 1) in block.comment_lines or (line_no + 1) in block.comment_lines:
        return None
    raw = text_of(block, node)
    body = _comment_body_if_checkable(raw)
    if body is None:
        return None
    comment_tokens = _identifier_tokens(body) - STOP_WORDS
    if len(comment_tokens) < 2:
        return None
    target_line = block.raw_lines[line_no] if line_no < len(block.raw_lines) else ""
    if not comment_tokens <= _identifier_tokens(target_line):
        return None
    return violation_at(
        block,
        line_no,
        RESTATING_SPEC,
        message=(
            f'Comment "{body}" restates the code below it -> delete it, '
            "or explain why the code does this."
        ),
    )


# Plain Comment Text For Single-Line Non-Directive Comments; None For Skipped Forms
def _comment_body_if_checkable(raw: str) -> str | None:
    if DOC_OR_SHEBANG_PREFIX.match(raw):
        return None
    if TIER_TAG_PATTERN.search(raw) is not None or IGNORE_PATTERN.search(raw) is not None:
        return None
    body = COMMENT_PREFIX.sub("", raw, count=1).strip()
    if not body or body.endswith(":") or body.isupper():
        return None
    if SKIP_COMMENT_PATTERN.search(body) or PROSE_PUNCTUATION_PATTERN.search(body):
        return None
    cleaned = body.rstrip(".").strip()
    words = WORD_PATTERN.findall(cleaned)
    # Multi-word Title-Case comments are summary headings (e.g. repo doc style), not slop.
    if len(words) >= 3 and all(word[0].isupper() for word in words):
        return None
    return cleaned


# Lowercased Words Split On Non-Alphanumeric And CamelCase Boundaries
def _identifier_tokens(text: str) -> frozenset[str]:
    split = CAMEL_BOUNDARY.sub(r"\1\3 \2\4", text)
    return frozenset(word.lower() for word in WORD_PATTERN.findall(split))


# Violation For An If Node Whose Condition Is Unmistakably Constant False Or Unpaired True
def _dead_branch_violation(
    block: ParsedBlock, node: TreeSitterNode, shape: GuardShape
) -> Violation | None:
    condition = _unwrap_parens(node.child_by_field_name("condition"))
    if condition is None:
        return None
    truth = _constant_truth(block, condition)
    if truth == "false":
        return violation_at(
            block,
            line_of(node),
            DEAD_BRANCH_SPEC,
            message="Constant false condition creates a dead branch -> remove the dead code.",
        )
    if truth == "true" and not _has_alternative(node, shape):
        return violation_at(
            block,
            line_of(node),
            DEAD_BRANCH_SPEC,
            message="Constant true condition without else/elif is redundant -> unwrap the body.",
        )
    return None


# Peel Nested Parentheses Off A Condition Expression
def _unwrap_parens(node: TreeSitterNode | None) -> TreeSitterNode | None:
    current = node
    while current is not None and current.type == "parenthesized_expression":
        if not current.named_children:
            return None
        current = current.named_children[0]
    return current


# "false", "true", Or None For Unmistakable Literal Boolean Or Zero Conditions
def _constant_truth(block: ParsedBlock, condition: TreeSitterNode) -> str | None:
    node_type = condition.type
    if node_type == "false":
        return "false"
    if node_type == "true":
        return "true"
    if node_type in BOOL_LITERAL_NODES:
        literal = text_of(block, condition).strip()
        if literal in {"false", "true"}:
            return literal
    if (
        block.spec.name in ZERO_CONDITION_LANGS
        and node_type in ZERO_LITERAL_NODES
        and text_of(block, condition).strip() == "0"
    ):
        return "false"
    return None


# Whether An If Clause Carries An Else Or Elif Branch
def _has_alternative(node: TreeSitterNode, shape: GuardShape) -> bool:
    if node.child_by_field_name("alternative") is not None:
        return True
    for child in node.children:
        if child.type in shape.else_nodes or child.type == "elif_clause":
            return True
        if shape.else_marker is not None and child.type == shape.else_marker:
            return True
    return False


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(VAGUE_NAME_SPEC, check_vague_fn_names),
    PlainBlockRule(RESTATING_SPEC, check_restating_comments),
    PlainBlockRule(DEAD_BRANCH_SPEC, check_dead_branches),
)
