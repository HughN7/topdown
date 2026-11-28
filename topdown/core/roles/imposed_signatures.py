"""Role IMPOSED_SIGNATURE: a member whose signature an enclosing supertype dictates.

Shared by CANON-03/arity and CANON-03/escape-bag, so both rules agree on which signatures the
author cannot change. Grammar node names appear only in the data table and the predicates below.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from topdown.core.ir.nodes import node_text
from topdown.core.models import ParsedBlock
from topdown.core.ts_node import TreeSitterNode

SWIFT_OVERRIDE = "override"
TYPESCRIPT_CLASSES = frozenset({"class_declaration", "abstract_class_declaration", "class"})


class ImposingContainer(NamedTuple):
    """Member-container node types for one grammar, and the test that makes one imposing."""

    node_types: frozenset[str]
    imposes: Callable[[TreeSitterNode], bool]


# [L0] Whether A Function Is A Member Whose Signature A Supertype Dictates (Override Or Conformance)
def is_imposed_signature(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if block.spec.name == "swift" and _has_override(block, fn_node):
        return True
    imposing = IMPOSING_CONTAINERS.get(block.spec.name)
    if imposing is None:
        return False
    container = nearest_ancestor(fn_node, imposing.node_types)
    return container is not None and imposing.imposes(container)


# [L1] Closest Ancestor Whose Type Is In The Given Set (Impl, Class, Extension Bodies Included)
def nearest_ancestor(node: TreeSitterNode, node_types: frozenset[str]) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type not in node_types:
        current = current.parent
    return current


# [L1] Swift `override` Member Modifier On The Function Declaration Itself
def _has_override(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return any(
        node_text(block.source_bytes, kid) == SWIFT_OVERRIDE
        for modifiers in fn_node.named_children
        if modifiers.type == "modifiers"
        for kid in modifiers.named_children
        if kid.type == "member_modifier"
    )


# [L2] Rust `impl Trait for T` Names A Trait; An Inherent `impl T` Does Not
def _rust_imposes(container: TreeSitterNode) -> bool:
    return container.child_by_field_name("trait") is not None


# [L2] Swift `extension T: P` Declares A Conformance (An Extension Without Inheritance Does Not)
def _swift_imposes(container: TreeSitterNode) -> bool:
    kind = container.child_by_field_name("declaration_kind")
    return (
        kind is not None
        and kind.type == "extension"
        and any(kid.type == "inheritance_specifier" for kid in container.named_children)
    )


# [L2] TypeScript `class C implements I`: a class_heritage holding an implements_clause
def _typescript_imposes(container: TreeSitterNode) -> bool:
    return any(
        kid.type == "class_heritage"
        and any(part.type == "implements_clause" for part in kid.named_children)
        for kid in container.named_children
    )


# Per-grammar member containers that impose their members' signatures (data, not logic).
IMPOSING_CONTAINERS: dict[str, ImposingContainer] = {
    "rust": ImposingContainer(frozenset({"impl_item"}), _rust_imposes),
    "swift": ImposingContainer(frozenset({"class_declaration"}), _swift_imposes),
    "typescript": ImposingContainer(TYPESCRIPT_CLASSES, _typescript_imposes),
    "tsx": ImposingContainer(TYPESCRIPT_CLASSES, _typescript_imposes),
}
