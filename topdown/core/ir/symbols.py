"""Function, container, and Rust cfg(test) collection over a parsed CST."""

from __future__ import annotations

import re
from collections.abc import Sequence

from topdown.core.ir.c_declarators import c_function_parts
from topdown.core.ir.nodes import node_text
from topdown.core.ir.zig_nodes import zig_returned_containers
from topdown.core.models import FunctionEntry, OverloadSpan
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

IDENT_NODE_TYPES = frozenset({"identifier", "simple_identifier", "property_identifier"})
RUST_COMMENT_TYPES = frozenset({"line_comment", "block_comment"})
CFG_TEST_PATTERN = re.compile(r"#\s*\[\s*cfg\s*\(\s*test\s*\)\s*\]")
SWIFT_KEYWORD_NAMES: dict[str, str] = {
    "init_declaration": "init",
    "deinit_declaration": "deinit",
    "subscript_declaration": "subscript",
}


# [L0] Collect Top-Level Function Entries
def collect_top_functions(
    root_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> tuple[FunctionEntry, ...]:
    return collect_block_functions(
        root_node.named_children,
        source_bytes,
        spec=spec,
        include_const_arrows=spec.supports_top_level_const_arrows,
    )


# [L0] Collect Functions Nested In Classes, Impls, And Modules
def collect_member_functions(
    root_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> tuple[FunctionEntry, ...]:
    members: list[FunctionEntry] = []
    for children in _member_containers(root_node, spec):
        members.extend(collect_block_functions(children, source_bytes, spec=spec))
    return tuple(members)


# [L0] Rust: 1-Based Lines Covered By Items Gated With A cfg(test) Attribute
def rust_cfg_test_lines(root_node: TreeSitterNode, source_bytes: bytes) -> frozenset[int]:
    lines: set[int] = set()
    stack: list[TreeSitterNode] = [root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        lines.update(_cfg_test_spans(node.named_children, source_bytes))
    return frozenset(lines)


# [L1] Collect Block Function Entries, Absorbing Python Overload Stubs
def collect_block_functions(
    children: Sequence[TreeSitterNode],
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    include_const_arrows: bool = False,
) -> tuple[FunctionEntry, ...]:
    entries: list[FunctionEntry] = []
    pending: list[tuple[str, OverloadSpan]] = []
    for child in children:
        if child.type in spec.comment_nodes:
            continue
        target = unwrap_function_node(child, spec)
        if target is None:
            pending = []
            entries.extend(unwrap_const_arrows(child, source_bytes) if include_const_arrows else ())
            continue
        name = extract_node_name(target, source_bytes)
        if name is None:
            pending = []
            continue
        span = OverloadSpan(
            child.start_point[0] + 1, target.start_point[0] + 1, target.end_point[0] + 1
        )
        if spec.name == "python" and is_python_overload(child):
            pending = [pair for pair in pending if pair[0] == name] + [(name, span)]
            continue
        absorbed = tuple(stub for stub_name, stub in pending if stub_name == name)
        pending = []
        entries.append(_entry_from(target, name, span, absorbed=absorbed))
    return tuple(entries)


# [L1] Container Child Lists That Can Hold Member Functions
def _member_containers(
    root_node: TreeSitterNode, spec: LanguageSpec
) -> list[Sequence[TreeSitterNode]]:
    containers: list[Sequence[TreeSitterNode]] = []
    if not spec.container_nodes:
        return containers
    stack = _descendable(root_node.named_children, spec)[::-1]
    while stack:
        node = stack.pop()
        stack.extend(_descendable(node.named_children, spec)[::-1])
        if node.type in spec.container_nodes:
            containers.append(node.named_children)
    if spec.name == "zig":
        containers.extend(container.named_children for container in _zig_returned(root_node))
    return containers


# [L2] Zig Containers Returned By A Fn Returning `type` (`return struct {...}`), File-Wide
def _zig_returned(root_node: TreeSitterNode) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack = [root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type == "function_declaration":
            found.extend(zig_returned_containers(node))
    return sorted(found, key=lambda node: node.start_byte)


# [L2] Unwrap `export? const name = (...) => { ... }` Into Function Entries
def unwrap_const_arrows(node: TreeSitterNode, source_bytes: bytes) -> tuple[FunctionEntry, ...]:
    decl = node
    if node.type == "export_statement":
        decl = next((ch for ch in node.named_children if ch.type == "lexical_declaration"), node)
    if decl.type != "lexical_declaration" or not any(ch.type == "const" for ch in decl.children):
        return ()
    entries = [
        _arrow_entry(var_decl, node.start_point[0] + 1, source_bytes)
        for var_decl in decl.named_children
        if var_decl.type == "variable_declarator"
    ]
    return tuple(entry for entry in entries if entry is not None)


# [L2] Detect Python Overload Decorators On A Decorated Definition
def is_python_overload(wrapper_node: TreeSitterNode) -> bool:
    if wrapper_node.type != "decorated_definition":
        return False
    decorators = [
        child
        for child in wrapper_node.named_children
        if child.type == "decorator" and child.named_children
    ]
    return any(_is_overload_expr(deco.named_children[0]) for deco in decorators)


# [L2] Children That Are Containers Or Wrappers But Not Functions
def _descendable(children: Sequence[TreeSitterNode], spec: LanguageSpec) -> list[TreeSitterNode]:
    return [
        child
        for child in children
        if unwrap_function_node(child, spec) is None
        and (child.type in spec.container_nodes or child.type in spec.wrapper_nodes)
    ]


# [L3] Unwrap Decorated Or Exported Function
def unwrap_function_node(node: TreeSitterNode, spec: LanguageSpec) -> TreeSitterNode | None:
    if node.type in spec.function_nodes:
        return node
    if node.type not in spec.wrapper_nodes:
        return None
    wrapped_units = spec.function_nodes | spec.default_export_nodes
    return next((child for child in node.named_children if child.type in wrapped_units), None)


# [L2] Extract A Function's Name (Swift Members With No Identifier: Keyword Or Property)
def extract_node_name(fn_node: TreeSitterNode, source_bytes: bytes) -> str | None:
    name_node = fn_node.child_by_field_name("name")
    if name_node is None:
        name_node = next(
            (child for child in fn_node.named_children if child.type in IDENT_NODE_TYPES), None
        )
    if name_node is None:
        name_node = c_function_parts(fn_node)[0]
    if name_node is None:
        return _unnamed_member_name(fn_node, source_bytes)
    return node_text(source_bytes, name_node)


# [L3] Unnamed Functions: Swift init/deinit/subscript Keyword Or Property Name, And `default`
def _unnamed_member_name(fn_node: TreeSitterNode, source_bytes: bytes) -> str | None:
    if fn_node.type in SWIFT_KEYWORD_NAMES:
        return SWIFT_KEYWORD_NAMES[fn_node.type]
    if fn_node.parent is not None and fn_node.parent.type == "export_statement":
        return "default"
    owner = fn_node.parent if fn_node.type == "computed_property" else None
    if owner is None:
        return None
    if owner.type in SWIFT_KEYWORD_NAMES:
        return SWIFT_KEYWORD_NAMES[owner.type]
    pattern = owner.child_by_field_name("name")
    return node_text(source_bytes, pattern) if pattern is not None else None


# [L3] Rust: Names Of Body-Less `mod name;` Declarations At Module Level
def rust_declared_mods(root_node: TreeSitterNode, source_bytes: bytes) -> tuple[str, ...]:
    names = [
        child.child_by_field_name("name")
        for child in root_node.named_children
        if child.type == "mod_item" and child.child_by_field_name("body") is None
    ]
    return tuple(node_text(source_bytes, node) for node in names if node is not None)


# [L3] Build A FunctionEntry From An Unwrapped Target
def _entry_from(
    target: TreeSitterNode, name: str, span: OverloadSpan, *, absorbed: tuple[OverloadSpan, ...]
) -> FunctionEntry:
    return FunctionEntry(
        name=name,
        node=target,
        start_line=span.start_line,
        end_line=span.end_line,
        outer_start_line=span.outer_start_line,
        overload_anchors=absorbed,
    )


# [L3] Build An Entry For `name = (...) => { ... }` With A Block Body
def _arrow_entry(
    var_decl: TreeSitterNode, outer_line: int, source_bytes: bytes
) -> FunctionEntry | None:
    name_node = var_decl.child_by_field_name("name")
    value = var_decl.child_by_field_name("value")
    is_arrow = value is not None and value.type == "arrow_function"
    body = value.child_by_field_name("body") if value is not None and is_arrow else None
    if name_node is None or name_node.type not in IDENT_NODE_TYPES:
        return None
    if value is None or body is None or body.type != "statement_block":
        return None
    return FunctionEntry(
        name=node_text(source_bytes, name_node),
        node=value,
        start_line=var_decl.start_point[0] + 1,
        end_line=value.end_point[0] + 1,
        outer_start_line=outer_line,
    )


# [L3] Detect @overload Or @typing.overload Expression
def _is_overload_expr(expr: TreeSitterNode) -> bool:
    if expr.type == "identifier":
        return expr.text == b"overload"
    obj = expr.child_by_field_name("object") if expr.type == "attribute" else None
    attr = expr.child_by_field_name("attribute") if expr.type == "attribute" else None
    return (
        obj is not None and attr is not None and obj.text == b"typing" and attr.text == b"overload"
    )


# [L3] Line Spans Of One Sibling List's cfg(test)-Gated Items
def _cfg_test_spans(siblings: Sequence[TreeSitterNode], source_bytes: bytes) -> set[int]:
    lines: set[int] = set()
    run_start, has_cfg = 0, False
    for child in siblings:
        if child.type in RUST_COMMENT_TYPES:
            continue
        if child.type == "attribute_item":
            run_start = run_start or child.start_point[0] + 1
            has_cfg = has_cfg or CFG_TEST_PATTERN.search(node_text(source_bytes, child)) is not None
            continue
        if has_cfg:
            lines.update(range(run_start, child.end_point[0] + 2))
        run_start, has_cfg = 0, False
    return lines
