"""CANON-05/complex-comprehension: a Python comprehension with several clauses, or an iterator chain
of five or more adapter calls in one expression (Rust, TypeScript, JavaScript, Swift)."""

from __future__ import annotations

from collections.abc import Iterator

from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.comprehensions import (
    COMPREHENSION_SHAPES,
    ITERATOR_CHAIN_SHAPES,
    ChainShape,
    ComprehensionShape,
)
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

MESSAGE = "complex comprehension: split into a named loop or named intermediate steps"
# A comprehension holds at most one for clause and one if clause; a second of either is complex.
MAX_CLAUSES_PER_KIND = 1
# An iterator chain with this many adapter calls in one expression is complex.
MIN_CHAIN_ADAPTERS = 5


# [L0] CANON-05/complex-comprehension: Comprehension Or Adapter Chain Too Dense To Read In One Step
def check_complex_comprehension(block: ParsedBlock) -> RuleOutcome:
    language = block.spec.name
    lines = [
        *_comprehension_lines(block.root_node, language),
        *_chain_lines(block.root_node, language),
    ]
    found = [
        Violation(block.file_path, line, "CANON-05", MESSAGE, category="complex-comprehension")
        for line in sorted(set(lines))
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L1] Start Lines Of Comprehensions That Are Complex; Empty For A Language With No Comprehension
def _comprehension_lines(root: TreeSitterNode, language: str) -> list[int]:
    shape = COMPREHENSION_SHAPES.get(language)
    if shape is None:
        return []
    return [
        _line(node)
        for node in _walk(root)
        if node.type in shape.nodes and _is_complex_comprehension(node, shape)
    ]


# [L2] Complex: More Than One For Clause, More Than One If Clause, Or A Comprehension Nested Inside
def _is_complex_comprehension(node: TreeSitterNode, shape: ComprehensionShape) -> bool:
    clauses = node.named_children
    for_count = sum(1 for clause in clauses if clause.type == shape.for_clause)
    if_count = sum(1 for clause in clauses if clause.type == shape.if_clause)
    if for_count > MAX_CLAUSES_PER_KIND or if_count > MAX_CLAUSES_PER_KIND:
        return True
    return _holds_comprehension(node, shape)


# [L1] Start Lines Of Adapter Chains With MIN_CHAIN_ADAPTERS Or More Adapter Calls. A Chain Is
# Counted Once, From Its Outermost Call: the receiver links below it are covered, not counted.
def _chain_lines(root: TreeSitterNode, language: str) -> list[int]:
    shape = ITERATOR_CHAIN_SHAPES.get(language)
    if shape is None:
        return []
    covered: set[tuple[int, int]] = set()
    lines: list[int] = []
    for node in _walk(root):
        if _span(node) in covered or _method_call(node, shape) is None:
            continue
        if _count_adapters(node, shape, covered) >= MIN_CHAIN_ADAPTERS:
            lines.append(_line(node))
    return lines


# [L2] Adapter Calls Down A Receiver Chain From `head`; Every Link Visited Is Marked Covered
def _count_adapters(head: TreeSitterNode, shape: ChainShape, covered: set[tuple[int, int]]) -> int:
    count = 0
    node = head
    link = _method_call(node, shape)
    while link is not None:
        method_name, receiver = link
        covered.add(_span(node))
        if method_name in shape.adapters:
            count += 1
        node = receiver
        link = _method_call(node, shape)
    return count


# [L3] Every Node Under `root`, Each Parent Before Its Children
def _walk(root: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.named_children)


# [L3] True When A Comprehension Node Sits Anywhere Below `node` (Iterative, Not A Helper Call)
def _holds_comprehension(node: TreeSitterNode, shape: ComprehensionShape) -> bool:
    stack = list(node.named_children)
    while stack:
        inner = stack.pop()
        if inner.type in shape.nodes:
            return True
        stack.extend(inner.named_children)
    return False


# [L3] A Method Call As (Method Name, Receiver), Or None For Any Node That Is Not One
def _method_call(node: TreeSitterNode, shape: ChainShape) -> tuple[str, TreeSitterNode] | None:
    if node.type != shape.call or not node.named_children:
        return None
    callee = node.named_children[0]
    if callee.type != shape.member or len(callee.named_children) < 2:
        return None
    receiver = callee.named_children[0]
    name_text = callee.named_children[-1].text or b""
    return name_text.lstrip(b".").decode("utf-8", errors="replace"), receiver


# [L3] Byte Span Of A Node, Which Identifies It Across Tree Walks
def _span(node: TreeSitterNode) -> tuple[int, int]:
    return node.start_byte, node.end_byte


# [L3] One-Based Start Line Of A Node
def _line(node: TreeSitterNode) -> int:
    return node.start_point[0] + 1


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(RuleSpec("CANON-05", "complex-comprehension"), check_complex_comprehension),
)
