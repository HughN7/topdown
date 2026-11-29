"""Tree primitives shared by the LLM-01 fragment detectors (names, call sites, node search)."""

from __future__ import annotations

import re

from topdown.core.ir.symbols import IDENT_NODE_TYPES
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.ts_node import TreeSitterNode

CALLEE_NAME_PATTERN = re.compile(r"[A-Za-z_]\w*")


# [L1] Every Call Node In The Block Whose Callee Name Is The Given Name
def call_sites(block: ParsedBlock, name: str) -> list[TreeSitterNode]:
    sites: list[TreeSitterNode] = []
    pending = [block.root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        if node.type in block.spec.call_nodes and callee_name(block, node) == name:
            sites.append(node)
    return sites


# [L1] Whether The Name Appears As An Identifier Outside Its Own Declaration And Every Call Span
def is_referenced_as_value(
    block: ParsedBlock, entry: FunctionEntry, sites: list[TreeSitterNode]
) -> bool:
    spans = [(site.start_byte, site.end_byte) for site in sites]
    declared = entry.node.child_by_field_name("name")
    if declared is not None:
        spans.append((declared.start_byte, declared.end_byte))
    pending = [block.root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        if node.type not in IDENT_NODE_TYPES or text_of(block, node) != entry.name:
            continue
        if not any(start <= node.start_byte and node.end_byte <= end for start, end in spans):
            return True
    return False


# [L1] Innermost Function Entry Whose Node Holds The Byte Offset, Or None At Module Level
def innermost_function(block: ParsedBlock, offset: int) -> FunctionEntry | None:
    holders = [
        entry
        for entry in all_functions(block)
        if entry.node.start_byte <= offset < entry.node.end_byte
    ]
    if not holders:
        return None
    return max(holders, key=lambda entry: entry.node.start_byte)


# [L2] Callee Name Of A Call: Its Last Identifier (`self._impl` gives `_impl`)
def callee_name(block: ParsedBlock, call: TreeSitterNode) -> str:
    callee = call.child_by_field_name("function")
    target = call.named_children[0] if callee is None else callee
    names = CALLEE_NAME_PATTERN.findall(text_of(block, target))
    return names[-1] if names else text_of(block, target)


# [L3] Whether Any Node Under The Root Has One Of The Given Types
def contains_type(root: TreeSitterNode, types: frozenset[str]) -> bool:
    pending = [root]
    while pending:
        node = pending.pop()
        if node.type in types:
            return True
        pending.extend(node.named_children)
    return False


# [L3] The Node Reached By Following A Field Chain From A Node, Or None
def container_of(node: TreeSitterNode, chain: tuple[str, ...]) -> TreeSitterNode | None:
    current: TreeSitterNode | None = node
    for field in chain:
        if current is None:
            return None
        current = current.child_by_field_name(field)
    return current


# [L3] Children Of A `modifiers` Child (Swift attributes live there)
def modifier_children(node: TreeSitterNode) -> list[TreeSitterNode]:
    return [
        child
        for group in node.named_children
        if group.type == "modifiers"
        for child in group.named_children
    ]


# [L3] Named Children Except Comments
def significant(block: ParsedBlock, node: TreeSitterNode) -> list[TreeSitterNode]:
    return [child for child in node.named_children if child.type not in block.spec.comment_nodes]


# [L3] Every Top-Level And Member Function Entry
def all_functions(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    return (*block.top_functions, *block.member_functions)


# [L3] Source Text Of A Node
def text_of(block: ParsedBlock, node: TreeSitterNode) -> str:
    return block.source_bytes[node.start_byte : node.end_byte].decode("utf-8", "replace")
