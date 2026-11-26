"""AST function, container, and overload collection helpers for Topdown analyzer."""

from __future__ import annotations

from typing import Any

from engine.models import FunctionEntry, OverloadSpan
from engine.specs import LanguageSpec

IDENT_NODE_TYPES = frozenset({"identifier", "simple_identifier", "property_identifier"})


# [L1] Collect Top-Level Function Entries
def collect_top_functions(root_node: Any, source_bytes: bytes, spec: LanguageSpec) -> list[FunctionEntry]:
    return collect_block_functions(
        root_node.named_children,
        source_bytes,
        spec=spec,
        include_const_arrows=spec.supports_top_level_const_arrows,
    )


# [L2] Collect Member Function Containers
def collect_member_containers(root_node: Any, spec: LanguageSpec) -> list[list[Any]]:
    if not spec.container_nodes:
        return []
    containers: list[list[Any]] = []
    stack = [
        child
        for child in reversed(root_node.named_children)
        if unwrap_function_node(child, spec) is None
        and (child.type in spec.container_nodes or child.type in spec.wrapper_nodes)
    ]
    while stack:
        node = stack.pop()
        children = node.named_children
        stack.extend(
            child
            for child in reversed(children)
            if unwrap_function_node(child, spec) is None
            and (child.type in spec.container_nodes or child.type in spec.wrapper_nodes)
        )
        if node.type in spec.container_nodes:
            containers.append(children)
    return containers


# [L2] Collect Block Function Entries
def collect_block_functions(
    children: list[Any],
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    include_const_arrows: bool = False,
) -> list[FunctionEntry]:
    """Collect function entries in a block while excluding Python @overload stubs and absorbing their headers."""
    entries: list[FunctionEntry] = []
    pending_overloads: list[tuple[str, OverloadSpan]] = []
    for child in children:
        if child.type in spec.comment_nodes:
            continue
        target = unwrap_function_node(child, spec)
        if target is None:
            pending_overloads = []
            entries.extend(unwrap_const_arrows(child, source_bytes) if include_const_arrows else ())
            continue
        name = extract_node_name(target, source_bytes)
        if name is None:
            pending_overloads = []
            continue
        span = OverloadSpan(child.start_point[0] + 1, target.start_point[0] + 1, target.end_point[0] + 1)
        if spec.name == "python" and is_python_overload(child):
            pending_overloads = [pair for pair in pending_overloads if pair[0] == name] + [(name, span)]
            continue
        absorbed = tuple(stub_span for stub_name, stub_span in pending_overloads if stub_name == name)
        pending_overloads = []
        entries.append(
            FunctionEntry(
                name=name,
                node=target,
                start_line=span.start_line,
                end_line=span.end_line,
                outer_start_line=span.outer_start_line,
                overload_anchors=absorbed,
            )
        )
    return entries


# [L3] Unwrap Decorated Or Exported Function
def unwrap_function_node(node: Any, spec: LanguageSpec) -> Any | None:
    if node.type in spec.function_nodes:
        return node
    if node.type not in spec.wrapper_nodes:
        return None
    for child in node.named_children:
        if child.type in spec.function_nodes:
            return child
    return None


# [L3] Detect Python Overload Decorator
def is_python_overload(wrapper_node: Any) -> bool:
    """Return True if a Python decorated_definition carries @overload or @typing.overload."""
    if wrapper_node.type != "decorated_definition":
        return False
    for child in wrapper_node.named_children:
        if child.type != "decorator" or not child.named_children:
            continue
        expr = child.named_children[0]
        obj = expr.child_by_field_name("object") if expr.type == "attribute" else None
        attr = expr.child_by_field_name("attribute") if expr.type == "attribute" else None
        is_direct = expr.type == "identifier" and expr.text == b"overload"
        is_qualified = obj is not None and attr is not None and obj.text == b"typing" and attr.text == b"overload"
        if is_direct or is_qualified:
            return True
    return False


# [L3] Extract AST Function Name
def extract_node_name(fn_node: Any, source_bytes: bytes) -> str | None:
    name_node = fn_node.child_by_field_name("name")
    if name_node is not None:
        return source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
    for child in fn_node.named_children:
        if child.type in IDENT_NODE_TYPES:
            return source_bytes[child.start_byte : child.end_byte].decode("utf-8", errors="replace")
    return None


# [L3] Unwrap Top-Level Const Arrows
def unwrap_const_arrows(node: Any, source_bytes: bytes) -> list[FunctionEntry]:
    """Unwrap export_statement? -> lexical_declaration (const) -> variable_declarator -> arrow_function (statement_block)."""
    decl_node = node
    if node.type == "export_statement":
        decl_node = next((ch for ch in node.named_children if ch.type == "lexical_declaration"), None)
    if decl_node is None or decl_node.type != "lexical_declaration":
        return []
    if not any(ch.type == "const" for ch in decl_node.children):
        return []
    outer_line = node.start_point[0] + 1
    entries: list[FunctionEntry] = []
    for var_decl in decl_node.named_children:
        if var_decl.type != "variable_declarator":
            continue
        name_node = var_decl.child_by_field_name("name")
        val_node = var_decl.child_by_field_name("value")
        body_node = val_node.child_by_field_name("body") if val_node is not None and val_node.type == "arrow_function" else None
        if name_node is None or name_node.type not in IDENT_NODE_TYPES or body_node is None or body_node.type != "statement_block":
            continue
        name = source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
        entries.append(
            FunctionEntry(
                name=name,
                node=val_node,
                start_line=var_decl.start_point[0] + 1,
                end_line=val_node.end_point[0] + 1,
                outer_start_line=outer_line,
            )
        )
    return entries
