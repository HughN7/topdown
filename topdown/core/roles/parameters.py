"""Parameter nodes of one function, whatever each grammar calls its parameter container."""

from __future__ import annotations

from topdown.core.ir.c_declarators import c_function_parts
from topdown.core.ir.zig_nodes import zig_parameters
from topdown.core.ts_node import TreeSitterNode


# [L0] Parameter Nodes Of One Function (C And Zig Keep Them Outside A `parameters` Field)
def parameter_nodes(fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    container = (
        fn_node.child_by_field_name("parameters")
        or c_function_parts(fn_node)[1]
        or zig_parameters(fn_node)
    )
    if container is None:
        return [kid for kid in fn_node.named_children if kid.type == "parameter"]
    return [kid for kid in container.named_children if not kid.type.endswith("comment")]
