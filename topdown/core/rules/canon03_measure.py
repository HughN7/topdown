"""AST measurement of inline generic nesting depth and anonymous tuple width in type annotations."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.ir.nodes import node_text
from topdown.core.models import TypeComplexity
from topdown.core.roles.type_laundering import NAMED_TUPLE_ELEMENT_NODES
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

TRANSPARENT_WRAPPERS = frozenset(
    {
        "Optional",
        "Union",
        "Annotated",
        "Final",
        "ClassVar",
        "Required",
        "NotRequired",
        "ReadOnly",
        "Awaitable",
        "Coroutine",
        "Promise",
        "Readonly",
        "Partial",
        "NonNullable",
        "Awaited",
        "Option",
        "Result",
        "Box",
        "Arc",
        "Rc",
        "Pin",
        "Future",
    }
)
SWIFT_TYPE_NODES = frozenset(
    {"user_type", "tuple_type", "array_type", "dictionary_type", "optional_type"}
)
SKIP_SCOPES = frozenset(
    {
        "class_definition",
        "class_declaration",
        "class_expression",
        "struct_item",
        "impl_item",
        "enum_item",
        "type_alias_declaration",
        "typealias_declaration",
        "type_item",
        "type_spec",
    }
)
DECL_PARENTS = frozenset(
    {
        "typed_parameter",
        "typed_default_parameter",
        "function_definition",
        "assignment",
        "required_parameter",
        "optional_parameter",
        "function_declaration",
        "method_definition",
        "arrow_function",
        "function_expression",
        "variable_declarator",
        "parameter",
        "function_item",
        "let_declaration",
        "type_annotation",
        "parameter_declaration",
        "variadic_parameter_declaration",
        "method_declaration",
        "var_spec",
    }
)
CONTAINER_TYPES = frozenset({"array_type", "dictionary_type", "map_type", "slice_type"})
TYPE_ARG_NODES = frozenset({"type_parameter", "type_arguments"})
Frontier = list[tuple[TreeSitterNode, int]]


class Step(NamedTuple):
    """One measured node: depth reached, tuple width seen, and children still to visit."""

    depth: int
    width: int
    children: Frontier


# [L0] Type-Annotation Root Nodes Reachable From A Function Without Entering Nested Scopes
def collect_type_nodes(fn_node: TreeSitterNode, spec: LanguageSpec) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack: list[tuple[TreeSitterNode, str, str | None]] = [(fn_node, "", None)]
    while stack:
        node, parent_type, field = stack.pop()
        if node is not fn_node and (node.type in spec.function_nodes or node.type in SKIP_SCOPES):
            continue
        is_root = parent_type in DECL_PARENTS and _is_type_root(spec.name, node, field)
        if node is not fn_node and is_root:
            found.append(node)
            continue
        named = [(idx, kid) for idx, kid in enumerate(node.children) if kid.is_named]
        stack.extend(
            (kid, node.type, node.field_name_for_child(idx)) for idx, kid in reversed(named)
        )
    return found


# [L0] Max Generic Depth And Max Anonymous Tuple Width Of One Type Annotation
def measure_type(
    type_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> TypeComplexity:
    max_depth = 0
    max_width = 0
    stack: Frontier = [(type_node, 0)]
    while stack:
        node, depth = stack.pop()
        step = _step(node, depth, source_bytes=source_bytes, spec=spec)
        max_depth = max(max_depth, step.depth)
        max_width = max(max_width, step.width)
        stack.extend(step.children)
    return TypeComplexity(max_depth=max_depth, max_tuple_width=max_width)


# [L3] Whether A Node Is The Annotation Root For The Language Under A Declaration Parent
def _is_type_root(lang: str, node: TreeSitterNode, field: str | None) -> bool:
    if lang == "python":
        return node.type == "type"
    if lang in {"typescript", "tsx"}:
        return node.type == "type_annotation"
    if lang == "rust":
        return field in {"type", "return_type"}
    if lang == "swift":
        return node.type in SWIFT_TYPE_NODES
    return lang == "go" and field in {"type", "result"}


# [L1] Measure One Node And Return Its Children With Updated Depth
def _step(node: TreeSitterNode, depth: int, *, source_bytes: bytes, spec: LanguageSpec) -> Step:
    if node.type in {"generic_type", "user_type"}:
        return _generic_step(node, depth, source_bytes=source_bytes, spec=spec)
    if node.type == "tuple_type":
        elems = [kid for kid in node.named_children if kid.type != "comment"]
        nxt = depth + 1 if elems else depth
        width = 0 if _is_named_tuple(elems) else len(elems)
        return Step(nxt, width, [(kid, nxt) for kid in elems])
    if node.type in CONTAINER_TYPES:
        return Step(depth + 1, 0, [(kid, depth + 1) for kid in node.named_children])
    return Step(depth, 0, [(kid, depth) for kid in node.named_children])


# [L2] Whether Every Element Of A Tuple Type Is Labeled (`[start: number, end: number]`)
def _is_named_tuple(elems: list[TreeSitterNode]) -> bool:
    return bool(elems) and all(kid.type in NAMED_TUPLE_ELEMENT_NODES for kid in elems)


# [L2] Generic/User Type Node: depth bump unless transparent, plus Python tuple width
def _generic_step(
    node: TreeSitterNode, depth: int, *, source_bytes: bytes, spec: LanguageSpec
) -> Step:
    named = node.named_children
    has_args = any(kid.type in TYPE_ARG_NODES for kid in named)
    base = _base_name(named[0], source_bytes) if named else ""
    bumps = (node.type == "generic_type" or has_args) and base not in TRANSPARENT_WRAPPERS
    nxt = depth + 1 if bumps else depth
    width = _python_tuple_width(node, base, source_bytes) if spec.name == "python" else 0
    return Step(nxt, width, [(kid, nxt) for kid in named[1:]])


# [L3] Final Path Segment Of A Generic Base Type Name
def _base_name(base: TreeSitterNode, source_bytes: bytes) -> str:
    raw = node_text(source_bytes, base)
    return raw.rsplit("::", 1)[-1].rsplit(".", 1)[-1].strip()


# [L3] Element Count Of `tuple[...]` / `Tuple[...]` (0 for variadic `tuple[X, ...]`)
def _python_tuple_width(node: TreeSitterNode, base: str, source_bytes: bytes) -> int:
    if base not in {"tuple", "Tuple"}:
        return 0
    params = next((kid for kid in node.named_children if kid.type == "type_parameter"), None)
    if params is None:
        return 0
    args = [kid for kid in params.named_children if kid.type != "comment"]
    is_variadic = len(args) == 2 and node_text(source_bytes, args[1]).strip() == "..."
    return 0 if is_variadic else len(args)
