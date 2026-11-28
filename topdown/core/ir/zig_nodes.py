"""Zig node reads: a fn keeps parameters in an unnamed `parameters` child; names bind outside."""

from __future__ import annotations

from topdown.core.ts_node import TreeSitterNode

ZIG_CONTAINER_NODES = frozenset(
    {"struct_declaration", "enum_declaration", "union_declaration", "opaque_declaration"}
)


# [L3] The `parameters` List Child Of A Zig Function Node (None For Any Other Node)
def zig_parameters(node: TreeSitterNode) -> TreeSitterNode | None:
    if node.type != "function_declaration":
        return None
    return next((child for child in node.named_children if child.type == "parameters"), None)


# [L1] Name Of A Zig Container: Its `const Name = struct {...}` Binding, Else The Generic Fn Name
def zig_container_name(container: TreeSitterNode) -> TreeSitterNode | None:
    declaration = container.parent
    if declaration is not None and declaration.type == "variable_declaration":
        return next((kid for kid in declaration.named_children if kid.type == "identifier"), None)
    generic = zig_generic_function(container)
    return None if generic is None else generic.child_by_field_name("name")


# [L1] Containers A Zig Fn Returns Directly (`return struct {...}`), Not Entering Nested Fns
def zig_returned_containers(fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    if not _returns_type(fn_node):
        return found
    stack = [kid for kid in fn_node.named_children if kid.type == "block"]
    while stack:
        node = stack.pop()
        if node.type == "function_declaration":
            continue
        if node.type in ZIG_CONTAINER_NODES and zig_generic_function(node) == fn_node:
            found.append(node)
        stack.extend(node.named_children)
    return found


# [L2] The Fn Returning `type` Whose `return struct {...}` Is This Container (None Otherwise)
def zig_generic_function(container: TreeSitterNode) -> TreeSitterNode | None:
    if container.type not in ZIG_CONTAINER_NODES:
        return None
    parent = container.parent
    if parent is None or parent.type != "return_expression":
        return None
    current = parent.parent
    while current is not None and current.type != "function_declaration":
        current = current.parent
    return current if current is not None and _returns_type(current) else None


# [L3] Every `test "..." { }` Declaration In A Zig Tree, In Source Order
def zig_test_nodes(root: TreeSitterNode) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "test_declaration":
            found.append(node)
            continue
        stack.extend(node.named_children)
    return sorted(found, key=lambda node: node.start_byte)


# [L3] True When A Zig Parameter Is `comptime X: type`, A Generic Type Parameter
def zig_is_type_parameter(param: TreeSitterNode) -> bool:
    declared = param.child_by_field_name("type")
    return param.type == "parameter" and declared is not None and declared.text == b"type"


# [L3] True When A Zig Fn's Declared Return Type Is `type`
def _returns_type(fn_node: TreeSitterNode) -> bool:
    kids = fn_node.named_children
    body_at = next((at for at, kid in enumerate(kids) if kid.type == "block"), None)
    return body_at is not None and body_at > 0 and kids[body_at - 1].text == b"type"
