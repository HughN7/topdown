"""Zig node reads: a fn keeps parameters in an unnamed `parameters` child; names bind outside."""

from __future__ import annotations

from topdown.core.ts_node import TreeSitterNode


# [L3] The `parameters` List Child Of A Zig Function Node (None For Any Other Node)
def zig_parameters(node: TreeSitterNode) -> TreeSitterNode | None:
    if node.type != "function_declaration":
        return None
    return next((child for child in node.named_children if child.type == "parameters"), None)


# [L3] Name Of A Zig Container: The Identifier Its `const Name = struct {...}` Declaration Binds
def zig_container_name(container: TreeSitterNode) -> TreeSitterNode | None:
    declaration = container.parent
    if declaration is None or declaration.type != "variable_declaration":
        return None
    return next((kid for kid in declaration.named_children if kid.type == "identifier"), None)
