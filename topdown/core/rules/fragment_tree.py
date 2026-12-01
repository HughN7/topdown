"""Tree primitives shared by the LLM-01 fragment detectors (names, call sites, node search)."""

from __future__ import annotations

import functools
import re

from topdown.core.ir.imports import parse_import_targets
from topdown.core.ir.symbols import IDENT_NODE_TYPES
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.fragments import STDLIB_IMPORT_ROOTS
from topdown.core.ts_node import TreeSitterNode

CALLEE_NAME_PATTERN = re.compile(r"[A-Za-z_]\w*")
IMPORT_ROOT_SPLIT = re.compile(r"::|[./]")
RECEIVER_PATTERN = re.compile(r"(.+)(?:\.|::|->)\s*[A-Za-z_]\w*\Z", re.DOTALL)


# [L1] Every Call Node In The Block Whose Callee Name Is The Given Name
def call_sites(block: ParsedBlock, name: str) -> list[TreeSitterNode]:
    index = _call_sites_by_name(block.root_node, block.source_bytes, block.spec.call_nodes)
    return list(index.get(name, ()))


# One file's call sites are indexed once and asked for by name per function. Holding the last two
# root nodes keeps only the current file's tree alive; a new file parses to a new root.
@functools.lru_cache(maxsize=2)
# [L2] Every Call Node Of One Tree Grouped By Callee Name, In Traversal Order
def _call_sites_by_name(
    root_node: TreeSitterNode, source_bytes: bytes, call_nodes: frozenset[str]
) -> dict[str, tuple[TreeSitterNode, ...]]:
    grouped: dict[str, list[TreeSitterNode]] = {}
    pending = [root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        if node.type not in call_nodes:
            continue
        target = callee_node(node)
        text = source_bytes[target.start_byte : target.end_byte].decode("utf-8", "replace")
        names = CALLEE_NAME_PATTERN.findall(text)
        grouped.setdefault(names[-1] if names else text, []).append(node)
    return {name: tuple(sites) for name, sites in grouped.items()}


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
    target = callee_node(call)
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
    children: list[TreeSitterNode] = []
    for group in node.named_children:
        if group.type == "modifiers":
            children.extend(group.named_children)
    return children


# [L3] Named Children Except Comments
def significant(block: ParsedBlock, node: TreeSitterNode) -> list[TreeSitterNode]:
    return [child for child in node.named_children if child.type not in block.spec.comment_nodes]


# [L3] Every Top-Level And Member Function Entry
def all_functions(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    return (*block.top_functions, *block.member_functions)


# [L2] Receiver Text Of A Call's Callee (`self.store` For `self.store.get(k)`), None For A Bare Name
def callee_receiver(block: ParsedBlock, call: TreeSitterNode) -> str | None:
    match = RECEIVER_PATTERN.match(text_of(block, callee_node(call)))
    return None if match is None else match.group(1).strip()


# [L3] The Callee Node Of A Call: Its `function` Field, Or The First Named Child
def callee_node(call: TreeSitterNode) -> TreeSitterNode:
    callee = call.child_by_field_name("function")
    return call.named_children[0] if callee is None else callee


# [L2] Identifiers Of Every Import Statement That Reaches Project Code (Relative Or Non-Stdlib)
def project_import_names(block: ParsedBlock) -> frozenset[str]:
    names: set[str] = set()
    for statement in _import_statements(block):
        text = text_of(block, statement)
        targets = parse_import_targets(text, block.spec.name)
        if any(is_project_import_target(block.spec.name, target) for target in targets):
            names.update(CALLEE_NAME_PATTERN.findall(text))
    return frozenset(names)


# [L3] Whether An Import Target Reaches Project Code: Relative, Or Its Root Is Not Stdlib
def is_project_import_target(lang_name: str, target: str) -> bool:
    if target.startswith((".", "/")):
        return True
    root = IMPORT_ROOT_SPLIT.split(target.removeprefix("node:"), maxsplit=1)[0]
    return root not in STDLIB_IMPORT_ROOTS[lang_name]


# [L3] Every Import Statement Node, Without Descending Into One
def _import_statements(block: ParsedBlock) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    pending = [block.root_node]
    while pending:
        node = pending.pop()
        if node.type in block.spec.import_nodes:
            found.append(node)
        else:
            pending.extend(node.named_children)
    return found


# [L3] Source Text Of A Node
def text_of(block: ParsedBlock, node: TreeSitterNode) -> str:
    return block.source_bytes[node.start_byte : node.end_byte].decode("utf-8", "replace")
