"""CANON-07/edit-narration: comments that narrate the edit ("now uses X") instead of saying why."""

from __future__ import annotations

import re

from topdown.core.ir.comments import IGNORE_PATTERN, TIER_TAG_PATTERN
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon03_walk import line_of, text_of, violation_at
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

NARRATION_PATTERN = re.compile(
    r"^(?:now |added |changed to |changed \S.* to |previously|no longer|as requested"
    r"|updated to|new:|fix for the above)",
    re.IGNORECASE,
)
# Comment marker at the start (`#`, `//`, `///`, `//!`, `/*`, `/**`) and a block comment's `*/`.
COMMENT_OPENER = re.compile(r"^\s*(?:#+|//+|/\*+)[!*/]*\s*")
COMMENT_CLOSER = re.compile(r"\s*\*+/\s*$")
EXCERPT_CHARS = 40
EDIT_SPEC = RuleSpec("CANON-07", "edit-narration")


# [L0] CANON-07/edit-narration: Comments That Narrate The Edit Instead Of Saying Why
def check_edit_narration(block: ParsedBlock) -> RuleOutcome:
    found = [_narration_violation(block, node) for node in _comment_nodes(block)]
    return RuleOutcome(tuple(hit for hit in found if hit is not None), frozenset())


# [L1] Comment Nodes Of The Block, Picked By CST Kind From The Language Spec (Not Text Prefixes)
def _comment_nodes(block: ParsedBlock) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack: list[TreeSitterNode] = [block.root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.type in block.spec.comment_nodes:
            found.append(node)
    return found


# [L1] Violation For One Comment Whose Body Narrates The Edit; None For Directives And Why-Comments
def _narration_violation(block: ParsedBlock, node: TreeSitterNode) -> Violation | None:
    text = text_of(block, node)
    if _is_directive(text):
        return None
    body = _comment_body(text)
    if NARRATION_PATTERN.match(body) is None:
        return None
    excerpt = body[:EXCERPT_CHARS]
    return violation_at(
        block,
        line_of(node),
        EDIT_SPEC,
        message=(
            f'Comment narrates the edit ("{excerpt}") -> '
            "delete it, or say why the code is this way."
        ),
    )


# [L3] Directive Comments (Tier Tags And Waiver Lines) Never Count As Narration
def _is_directive(text: str) -> bool:
    return TIER_TAG_PATTERN.search(text) is not None or IGNORE_PATTERN.search(text) is not None


# [L3] Comment Text With Its Marker And Block-Comment Closer Removed, Then Trimmed
def _comment_body(text: str) -> str:
    return COMMENT_CLOSER.sub("", COMMENT_OPENER.sub("", text, count=1)).strip()


BLOCK_RULES: tuple[PlainBlockRule, ...] = (PlainBlockRule(EDIT_SPEC, check_edit_narration),)
