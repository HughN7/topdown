"""CANON-03 dedupe: a Swift protocol requirement with a default implementation in an extension of
the same protocol is judged once, at the default (the body is there), not at both places.
"""

from __future__ import annotations

from topdown.core.ir.nodes import node_text
from topdown.core.models import ParsedBlock
from topdown.core.ts_node import TreeSitterNode


# [L0] Whether A Swift Protocol Requirement Has A Same-Signature Default In A Protocol Extension
def has_extension_default(block: ParsedBlock, requirement: TreeSitterNode) -> bool:
    if block.spec.name != "swift":
        return False
    owner = requirement.parent
    while owner is not None and owner.type != "protocol_declaration":
        owner = owner.parent
    if owner is None:
        return False
    name = owner.child_by_field_name("name")
    protocol = "" if name is None else node_text(block.source_bytes, name)
    wanted = (protocol, _header(block, requirement))
    return wanted in _extension_defaults(block)


# [L1] (Extended Type, Whitespace-Free Header) Of Every Function Declared In A Swift Extension
def _extension_defaults(block: ParsedBlock) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    stack = [block.root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        kind = node.child_by_field_name("declaration_kind")
        if node.type != "class_declaration" or kind is None or kind.type != "extension":
            continue
        name = node.child_by_field_name("name")
        extended = "" if name is None else node_text(block.source_bytes, name)
        keys.update(_functions_under(block, node, extended))
    return keys


# [L2] (Owner, Header) Of Each Function Declaration Below One Node
def _functions_under(block: ParsedBlock, root: TreeSitterNode, owner: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type == "function_declaration":
            found.append((owner, _header(block, node)))
    return found


# [L3] A Function Header From Its Name To Its Body, Whitespace Removed
def _header(block: ParsedBlock, node: TreeSitterNode) -> str:
    name = node.child_by_field_name("name")
    body = node.child_by_field_name("body")
    start = node.start_byte if name is None else name.start_byte
    end = node.end_byte if body is None else body.start_byte
    return "".join(block.source_bytes[start:end].decode("utf-8", "replace").split())
