"""Name, signature and line-bound helpers behind `unit_symbols` (pure CST reads)."""

from __future__ import annotations

import re
from collections.abc import Collection

from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.ts_node import TreeSitterNode

ANONYMOUS_NODES = frozenset(
    {"lambda", "arrow_function", "closure_expression", "lambda_literal", "func_literal"}
)
EXPRESSION_NODES = frozenset({"function_expression", "function", "generator_function"})
BINDER_NODES = frozenset({"identifier", "simple_identifier", "property_identifier"})
SELF_PARAMETERS = frozenset({"self", "cls"})
GO_RECEIVER = re.compile(r"\*?\s*([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*\)\s*$")


# [L3] Joined Qualified Name
def qualified(prefix: str, joiner: str, name: str) -> str:
    return f"{prefix}{joiner}{name}" if prefix else name


# [L3] 1-Based Line Bounds Including A Decorator Or Export Wrapper
def line_bounds(node: TreeSitterNode, wrapper_nodes: Collection[str]) -> tuple[int, int]:
    outer = node.parent if node.parent is not None else node
    first = outer if outer.type in wrapper_nodes else node
    return first.start_point[0] + 1, node.end_point[0] + 1


# [L3] Go Methods Qualify With Their Receiver Type
def receiver_name(node: TreeSitterNode, source_bytes: bytes) -> str | None:
    receiver = node.child_by_field_name("receiver") if node.type == "method_declaration" else None
    if receiver is None:
        return None
    match = GO_RECEIVER.search(node_text(source_bytes, receiver))
    return None if match is None else match.group(1)


# [L2] Name Of A Callable Node, Or None When Anonymous
def function_name(node: TreeSitterNode, source_bytes: bytes) -> str | None:
    if node.type in ANONYMOUS_NODES:
        return _bound_name(node, source_bytes)
    if node.type in EXPRESSION_NODES:
        field = node.child_by_field_name("name")
        if field is not None:
            return node_text(source_bytes, field)
        return _bound_name(node, source_bytes) or extract_node_name(node, source_bytes)
    return extract_node_name(node, source_bytes)


# [L3] `const name = <callable>` Binds The Callable To `name`
def _bound_name(node: TreeSitterNode, source_bytes: bytes) -> str | None:
    parent = node.parent
    if parent is None or parent.type != "variable_declarator":
        return None
    target = parent.child_by_field_name("name")
    if target is None or target.type not in BINDER_NODES:
        return None
    return node_text(source_bytes, target)


# [L1] Name Of A Type-Like Node And The Joiner For Its Members
def type_name(node: TreeSitterNode, source_bytes: bytes) -> tuple[str | None, str]:
    if node.type == "impl_item":
        return _impl_name(node, source_bytes)
    name = node.child_by_field_name("name")
    joiner = "::" if node.type == "mod_item" else "."
    return (None if name is None else node_text(source_bytes, name)), joiner


# [L2] Rust Impl Name: `Type`, Or `Type as Trait` With `::` Member Joiner
def _impl_name(node: TreeSitterNode, source_bytes: bytes) -> tuple[str | None, str]:
    target = node.child_by_field_name("type")
    trait = node.child_by_field_name("trait")
    if target is None:
        return None, "."
    type_text = _strip_generics(node_text(source_bytes, target))
    if trait is None:
        return type_text, "."
    return f"{type_text} as {_strip_generics(node_text(source_bytes, trait))}", "::"


# [L3] Drop A Trailing `<...>` Generic Argument List
def _strip_generics(text: str) -> str:
    return text.split("<", 1)[0].strip()


# [L2] Arity (Swift: Argument Labels) Used To Tell Overloads Apart
def signature(node: TreeSitterNode, block: ParsedBlock) -> str:
    if block.spec.name == "swift":
        params = [child for child in node.named_children if child.type == "parameter"]
        return "".join(f"{_swift_label(param, block.source_bytes)}:" for param in params)
    params_node = node.child_by_field_name("parameters")
    if params_node is None:
        return "0"
    kept = [
        child
        for child in params_node.named_children
        if child.type in block.spec.param_nodes
        and child.type != "self_parameter"
        and node_text(block.source_bytes, child) not in SELF_PARAMETERS
    ]
    return str(len(kept))


# [L3] Swift External Argument Label (`_` When Suppressed Or Absent)
def _swift_label(param: TreeSitterNode, source_bytes: bytes) -> str:
    label = param.child_by_field_name("external_name") or param.child_by_field_name("name")
    return "_" if label is None else node_text(source_bytes, label)
