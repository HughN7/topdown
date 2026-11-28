"""C declarator-chain read: a function's name and parameter list live below its `declarator`."""

from __future__ import annotations

from topdown.core.ts_node import TreeSitterNode

WRAPPING_DECLARATORS = frozenset(
    {"pointer_declarator", "parenthesized_declarator", "attributed_declarator"}
)
CHAIN_DECLARATORS = WRAPPING_DECLARATORS | {"function_declarator"}
NAME_LEAVES = frozenset({"identifier", "field_identifier", "type_identifier"})
NO_PARTS: tuple[TreeSitterNode | None, TreeSitterNode | None] = (None, None)


# [L3] (Name Identifier, Parameter List) Of A C Definition Or Prototype; (None, None) Otherwise
def c_function_parts(node: TreeSitterNode) -> tuple[TreeSitterNode | None, TreeSitterNode | None]:
    function: TreeSitterNode | None = None
    current = node.child_by_field_name("declarator")
    while current is not None and current.type in CHAIN_DECLARATORS:
        function = current if current.type == "function_declarator" else function
        current = current.child_by_field_name("declarator") or next(
            iter(current.named_children), None
        )
    if function is None or current is None or current.type not in NAME_LEAVES:
        return NO_PARTS
    return current, function.child_by_field_name("parameters")
