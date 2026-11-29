"""LLM-03 bindings for Zig: parameters, `const`/`var` names, and `|payload|` captures."""

from __future__ import annotations

from topdown.core.ts_node import TreeSitterNode

Binding = tuple[TreeSitterNode, bool]
DECLARATION_KEYWORDS = frozenset({"var", "const"})


# [L1] Zig Names One Node Declares: A Value Parameter, A `const`/`var`, Or A `|capture|` List
def zig_bindings(node: TreeSitterNode) -> list[Binding]:
    if node.type == "parameter":
        return _parameter_binding(node)
    if node.type == "variable_declaration":
        return _declaration_binding(node)
    if node.type == "payload":
        return [(kid, True) for kid in node.named_children if kid.type == "identifier"]
    return []


# [L2] A `var`/`const` Declaration's Name. The grammar also parses a reassignment (`n += 1;`) and a
# discard (`_ = row;`) as variable_declaration with no `var`/`const` token: those bind nothing new
def _declaration_binding(node: TreeSitterNode) -> list[Binding]:
    if not any(kid.type in DECLARATION_KEYWORDS for kid in node.children):
        return []
    first = next((kid for kid in node.named_children if kid.type == "identifier"), None)
    return [] if first is None else [(first, False)]


# [L2] A Parameter's Name; `comptime T: type` Declares A Generic Type Parameter, Not A Binding
def _parameter_binding(node: TreeSitterNode) -> list[Binding]:
    name = node.child_by_field_name("name")
    declared = node.child_by_field_name("type")
    if name is None or (declared is not None and declared.text == b"type"):
        return []
    return [(name, False)]
