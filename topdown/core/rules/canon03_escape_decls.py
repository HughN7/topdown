"""CANON-03/escape-bag declarations: same-file type aliases that erase to an escape bag.

Swift `typealias Bag = [String: Any]` and Rust `type Bag = Box<dyn Any>` name an escape bag; a
signature that spells `Bag` reports like the unaliased type. One level of alias only (plan
decision 26): an alias of an alias does not resolve.
"""

from __future__ import annotations

from collections.abc import Callable

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import iter_nodes, text_of
from topdown.core.ts_node import TreeSitterNode

# Grammar data: the type-alias declaration node per language.
ALIAS_NODES: dict[str, str] = {"swift": "typealias_declaration", "rust": "type_item"}


# [L1] Alias Name -> Escape Snippet Of Its Aliased Type, For Every Same-File Alias That Erases
def erased_aliases(
    block: ParsedBlock,
    snippet_of: Callable[[ParsedBlock, TreeSitterNode], str | None],
) -> dict[str, str]:
    node_type = ALIAS_NODES.get(block.spec.name)
    if node_type is None:
        return {}
    found: dict[str, str] = {}
    for node in iter_nodes(block.root_node):
        if node.type != node_type:
            continue
        parts = _alias_parts(block, node)
        snippet = None if parts is None else snippet_of(block, parts[1])
        if parts is not None and snippet:
            found[parts[0]] = snippet
    return found


# [L2] (Name, Aliased Type Node) Of One Alias Declaration, Else None
def _alias_parts(block: ParsedBlock, node: TreeSitterNode) -> tuple[str, TreeSitterNode] | None:
    if block.spec.name == "rust":
        name, aliased = node.child_by_field_name("name"), node.child_by_field_name("type")
    else:
        kids = node.named_children
        name = next((kid for kid in kids if kid.type == "type_identifier"), None)
        aliased = kids[-1] if kids else None
    if name is None or aliased is None or aliased is name:
        return None
    return text_of(block, name), aliased
