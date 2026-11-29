"""CANON-03/arity exemption: Swift stored-field initializers (`init(x:, y:) { self.x = x ... }`).

An initializer is exempt only when its body does nothing but store each parameter into the
same-named stored property of its enclosing type; any other statement keeps it counted.
"""

from __future__ import annotations

from topdown.core.models import ParsedBlock
from topdown.core.roles.imposed_signatures import nearest_ancestor
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

SWIFT_INIT = "init_declaration"
SWIFT_TYPE = frozenset({"class_declaration"})
SWIFT_TYPE_MEMBER_MODIFIERS = frozenset({"static", "class"})


# [L0] Whether A Swift Initializer Only Stores Each Parameter In Its Same-Named Stored Property
def is_stored_field_init(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if block.spec.name != "swift" or fn_node.type != SWIFT_INIT:
        return False
    names = _param_names(block, fn_node)
    assigned = [_self_assignment(block, stmt) for stmt in _body_statements(block, fn_node)]
    if not names or None in names or None in assigned:
        return False
    stored = _stored_property_names(block, fn_node)
    return sorted(assigned) == sorted(names) and set(names) <= stored


# [L1] Internal Names Of The Swift Parameters (`_ a: Int` gives a; the argument label is ignored)
def _param_names(block: ParsedBlock, fn_node: TreeSitterNode) -> list[str | None]:
    names: list[str | None] = []
    for kid in fn_node.named_children:
        if kid.type != "parameter":
            continue
        name = kid.child_by_field_name("name")
        names.append(None if name is None else text_of(block, name))
    return names


# [L1] Statements Of An Initializer Body, Comments Dropped, Statement Lists Flattened
def _body_statements(block: ParsedBlock, fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    body = fn_node.child_by_field_name("body")
    if body is None:
        return []
    comments = block.spec.comment_nodes
    statements: list[TreeSitterNode] = []
    for child in body.named_children:
        if child.type == "statements":
            statements.extend(kid for kid in child.named_children if kid.type not in comments)
        elif child.type not in comments:
            statements.append(child)
    return statements


# [L2] Field Name When A Statement Is `self.<name> = <name>` With Plain `=`, Else None
def _self_assignment(block: ParsedBlock, stmt: TreeSitterNode) -> str | None:
    if stmt.type != "assignment":
        return None
    target = stmt.child_by_field_name("target")
    value = stmt.child_by_field_name("result")
    operator = stmt.child_by_field_name("operator")
    if target is None or value is None or operator is None or text_of(block, operator) != "=":
        return None
    target_text = "".join(text_of(block, target).split())
    if not target_text.startswith("self."):
        return None
    field = target_text[len("self.") :]
    return field if text_of(block, value).strip() == field else None


# [L1] Names Of The Instance Stored Properties (No Computed Body, Not `static`/`class`) In The Type
def _stored_property_names(block: ParsedBlock, fn_node: TreeSitterNode) -> set[str]:
    container = nearest_ancestor(fn_node, SWIFT_TYPE)
    body = None if container is None else container.child_by_field_name("body")
    if container is None or body is None:
        return set()
    names: set[str] = set()
    for prop in body.named_children:
        name = prop.child_by_field_name("name")
        is_stored = prop.child_by_field_name("computed_value") is None
        is_instance = prop.type == "property_declaration" and not _is_type_member(block, prop)
        if is_instance and name is not None and is_stored:
            names.add(text_of(block, name))
    return names


# [L2] Whether A Swift Property Is Declared `static` Or `class` (A Type Member, Not Instance State)
def _is_type_member(block: ParsedBlock, prop: TreeSitterNode) -> bool:
    for modifiers in prop.named_children:
        if modifiers.type != "modifiers":
            continue
        if any(
            text_of(block, modifier) in SWIFT_TYPE_MEMBER_MODIFIERS
            for modifier in modifiers.named_children
            if modifier.type == "property_modifier"
        ):
            return True
    return False
