"""CANON-03/escape-bag declarations: same-file type aliases that erase to an escape bag.

Swift `typealias Bag = [String: Any]` and Rust `type Bag = Box<dyn Any>` name an escape bag; a
signature that spells `Bag` reports like the unaliased type. One level of alias only (plan
decision 26): an alias of an alias does not resolve.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import NamedTuple

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import Confidence, iter_nodes, text_of
from topdown.core.ts_node import TreeSitterNode

# Grammar data: the type-alias declaration node per language.
ALIAS_NODES: dict[str, str] = {"swift": "typealias_declaration", "rust": "type_item"}


# Lane T moves this wording to the language adapter's escape_bag_remedy at merge.
FIELD_MESSAGE = "Untyped escape bag '{snippet}' in stored field '{name}' {advice}"
COMPUTED_MESSAGE = "Untyped escape bag '{snippet}' in the computed property '{name}' {advice}"
# Swift modifiers that make a property a back reference, or a supertype's to declare
_EXEMPT_MODIFIERS = frozenset({"override", "weak", "unowned"})


class FieldGrammar(NamedTuple):
    field_nodes: frozenset[str]
    holder_nodes: frozenset[str]
    type_of: Callable[[TreeSitterNode], list[TreeSitterNode]]
    heritage_nodes: frozenset[str]


# [L3] Swift: the named children of a property's `type_annotation`
def _swift_field_types(node: TreeSitterNode) -> list[TreeSitterNode]:
    annotation = next((kid for kid in node.named_children if kid.type == "type_annotation"), None)
    return [] if annotation is None else list(annotation.named_children)


# [L3] Rust: the `type` field of a field declaration
def _rust_field_types(node: TreeSitterNode) -> list[TreeSitterNode]:
    declared = node.child_by_field_name("type")
    return [] if declared is None else [declared]


FIELD_GRAMMARS: dict[str, FieldGrammar] = {
    "swift": FieldGrammar(
        frozenset({"property_declaration"}),
        frozenset({"class_body", "enum_class_body"}),
        _swift_field_types,
        frozenset({"inheritance_specifier"}),
    ),
    "rust": FieldGrammar(
        frozenset({"field_declaration"}),
        frozenset({"field_declaration_list"}),
        _rust_field_types,
        frozenset(),
    ),
}
# Rust tuple-struct children that are not field types
_TUPLE_SKIPPED = frozenset({"visibility_modifier", "attribute_item"})


# [L0] (Type Node, Field Name, Confidence) Of Every Type-Member Field Whose Type Is An Escape Bag
def erased_fields(
    block: ParsedBlock,
    aliases: Mapping[str, str],
    snippet_of: Callable[..., str | None],
) -> list[tuple[TreeSitterNode, str, Confidence]]:
    grammar = FIELD_GRAMMARS.get(block.spec.name)
    if grammar is None:
        return []
    found: list[tuple[TreeSitterNode, str, Confidence]] = []
    escapes = partial(_has_escape, block, aliases, snippet_of)
    for node in iter_nodes(block.root_node):
        found.extend(_node_fields(block, grammar, node, escapes))
    return found


# [L1] Escaping Fields Declared At One Node (none for an override or weak/unowned property)
def _node_fields(
    block: ParsedBlock,
    grammar: FieldGrammar,
    node: TreeSitterNode,
    escapes: Callable[[TreeSitterNode], bool],
) -> list[tuple[TreeSitterNode, str, Confidence]]:
    if _is_exempt_property(block, node):
        return []
    found: list[tuple[TreeSitterNode, str, Confidence]] = []
    for declared, name in _field_types(block, grammar, node):
        hit = next((kid for kid in declared if escapes(kid)), None)
        if hit is None:
            continue
        # A `[AnyHashable: Any]` map is Foundation's userInfo shape: a review candidate
        foundation = "[AnyHashable:" in "".join(text_of(block, hit).split())
        confidence = "review-candidate" if foundation else _field_confidence(grammar, node)
        found.append((hit, name, confidence))
    return found


# [L3] Whether A Declared Type Node Holds An Escape Bag
def _has_escape(
    block: ParsedBlock,
    aliases: Mapping[str, str],
    snippet_of: Callable[..., str | None],
    type_node: TreeSitterNode,
) -> bool:
    return bool(snippet_of(block, type_node, aliases))


# [L2] (Declared Type Nodes, Name) For Each Field A Type-Member Holder Declares At Node
def _field_types(
    block: ParsedBlock, grammar: FieldGrammar, node: TreeSitterNode
) -> list[tuple[list[TreeSitterNode], str]]:
    if node.type == "ordered_field_declaration_list" and block.spec.name == "rust":
        kids = [kid for kid in node.named_children if kid.type not in _TUPLE_SKIPPED]
        return [([kid], str(index)) for index, kid in enumerate(kids)]
    parent = node.parent
    if node.type not in grammar.field_nodes or parent is None:
        return []
    if parent.type not in grammar.holder_nodes:
        return []
    return [(grammar.type_of(node), _field_name(block, node))]


# [L3] Declared Name Of A Swift property (its pattern) or Rust field (its `name` field)
def _field_name(block: ParsedBlock, node: TreeSitterNode) -> str:
    named = node.child_by_field_name("name")
    if named is None:
        named = next((kid for kid in node.named_children if kid.type == "pattern"), None)
    return "?" if named is None else text_of(block, named)


# [L3] Whether A Swift property is an override or a weak/unowned back reference
def _is_exempt_property(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if block.spec.name != "swift" or node.type != "property_declaration":
        return False
    mods = next((kid for kid in node.named_children if kid.type == "modifiers"), None)
    words = [] if mods is None else text_of(block, mods).replace("(", " ").split()
    return any(word in _EXEMPT_MODIFIERS for word in words)


# [L1] Whether The Escaping Type Node Belongs To A Swift computed property (getter, no storage)
def is_computed_property(type_node: TreeSitterNode) -> bool:
    annotation = type_node.parent
    declaration = None if annotation is None else annotation.parent
    return declaration is not None and any(
        kid.type == "computed_property" for kid in declaration.named_children
    )


# [L3] review-candidate when the enclosing type has a supertype that may require the property
def _field_confidence(grammar: FieldGrammar, node: TreeSitterNode) -> Confidence:
    owner = node.parent.parent if node.parent is not None else None
    heritage = owner is not None and any(
        kid.type in grammar.heritage_nodes for kid in owner.children
    )
    return "review-candidate" if heritage else "structural"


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
