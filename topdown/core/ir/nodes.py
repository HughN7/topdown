"""Tiny shared CST helpers (leaf utilities reused across IR modules)."""

from __future__ import annotations

from topdown.core.ts_node import TreeSitterNode


# [L3] Slice A Node's Text From Source Bytes
def node_text(source_bytes: bytes, node: TreeSitterNode) -> str:
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


# [L3] Decode Optional Node Bytes
def decode_text(raw: bytes | None) -> str:
    return (raw or b"").decode("utf-8", errors="replace")


# [L3] First Direct Child Of A Given Node Type
def first_child(node: TreeSitterNode, node_type: str) -> TreeSitterNode | None:
    return next((child for child in node.children if child.type == node_type), None)
