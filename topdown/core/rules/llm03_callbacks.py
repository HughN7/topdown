"""LLM-03 C callback context: the `void *` parameter of a callback-shaped function is fixed.

C has no closures, so a function's address is taken by naming it outside a call (`return f;`,
`stop(f, 1)`, `.run = f`). That function is a callback, and the `void *` parameter it takes is the
context its framework hands back unchanged, so the author cannot choose its name. A helper a
callback calls receives the same context, so the helper is callback-shaped too. Evidence is
same-file and matched by bare name, the same gap CALLBACK_REFERENCE has.
"""

from __future__ import annotations

import functools

from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.roles.binding_scope import enclosing_scope, is_indirect_binding
from topdown.core.rules.canon03_walk import iter_nodes
from topdown.core.ts_node import TreeSitterNode

# Declaration-side fields a name occupies without taking its address (the callee, a declarator)
NON_VALUE_FIELDS = ("function", "declarator")


# [L0] Whether A C Binding Is The `void *` Context Of A Callback-Shaped Function
def is_callback_context(block: ParsedBlock, node: TreeSitterNode, declared: str | None) -> bool:
    # Justification: only C spells a callback context as `void *`; the other grammars have none
    if block.spec.name != "c" or declared != "void" or not is_indirect_binding(node):
        return False
    owner = enclosing_scope("c", node)
    name = None if owner is None else extract_node_name(owner, block.source_bytes)
    return name is not None and name in callback_function_names(block.root_node, block.source_bytes)


# [L1] Names Of The Functions Whose Address Is Taken, And Of The Helpers They Call (same file)
@functools.lru_cache(maxsize=1)
def callback_function_names(root_node: TreeSitterNode, source_bytes: bytes) -> frozenset[str]:
    functions = _function_nodes(root_node, source_bytes)
    pending = list(_value_names(root_node, source_bytes) & set(functions))
    reached: set[str] = set()
    while pending:
        name = pending.pop()
        if name in reached:
            continue
        reached.add(name)
        pending.extend(_called_names(functions[name], source_bytes) & set(functions))
    return frozenset(reached)


# [L2] Every C function definition in the file, by its name (the last one wins for a repeat name)
def _function_nodes(root_node: TreeSitterNode, source_bytes: bytes) -> dict[str, TreeSitterNode]:
    functions: dict[str, TreeSitterNode] = {}
    for node in iter_nodes(root_node):
        name = extract_node_name(node, source_bytes) if node.type == "function_definition" else None
        if name is not None:
            functions[name] = node
    return functions


# [L2] Identifiers used as values: not a callee or declarator, so the name is taken, not called
def _value_names(root_node: TreeSitterNode, source_bytes: bytes) -> set[str]:
    return {
        node_text(source_bytes, node)
        for node in iter_nodes(root_node)
        if node.type == "identifier" and _is_plain_value(node)
    }


# [L3] Whether An Identifier Sits in a value position (its parent does not name it as a callee or
# declarator)
def _is_plain_value(node: TreeSitterNode) -> bool:
    parent = node.parent
    if parent is None:
        return False
    for field in NON_VALUE_FIELDS:
        child = parent.child_by_field_name(field)
        if child is not None and (child.start_byte, child.end_byte) == (
            node.start_byte,
            node.end_byte,
        ):
            return False
    return True


# [L2] Bare names of the functions a function body calls directly
def _called_names(fn_node: TreeSitterNode, source_bytes: bytes) -> set[str]:
    names: set[str] = set()
    for node in iter_nodes(fn_node):
        callee = node.child_by_field_name("function") if node.type == "call_expression" else None
        if callee is not None and callee.type == "identifier":
            names.add(node_text(source_bytes, callee))
    return names
