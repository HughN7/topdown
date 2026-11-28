"""Lifecycle-boolean declaration finders for TS/JS, Rust, Swift, and Go (state-candidate)."""

from __future__ import annotations

import re
from collections.abc import Callable

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_state_py import LIFECYCLE_NAME
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

DeclFinder = Callable[[ParsedBlock, TreeSitterNode], list[str]]
CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
TS_BOOL_VALUE = re.compile(
    r"^(?:true|false|\$state\s*\(\s*(?:true|false)\s*\)|\$state\s*<\s*boolean\s*>.*)$", re.DOTALL
)
BOOL_LITERALS = frozenset({"true", "false"})
TS_PARAMS = frozenset({"required_parameter", "optional_parameter"})
TS_DECLS = TS_PARAMS | frozenset(
    {"variable_declarator", "public_field_definition", "field_definition", "property_signature"}
)
TS_NAME_TYPES = frozenset({"identifier", "property_identifier"})


# [L0] Lifecycle Boolean Names Declared By One Node, For The Block's Language
def declared_flags(block: ParsedBlock, node: TreeSitterNode) -> list[str]:
    finder = FINDERS.get(block.spec.name)
    return [] if finder is None else finder(block, node)


# [L1] TS/JS Parameters, Declarators, Fields, And Interface Properties
def _ts_flags(block: ParsedBlock, node: TreeSitterNode) -> list[str]:
    hook_name = _use_state_name(block, node)
    if hook_name is not None:
        return _lifecycle([hook_name])
    if node.type not in TS_DECLS:
        return []
    name = _ts_name_node(node)
    if name is None or name.type not in TS_NAME_TYPES:
        return []
    value = node.child_by_field_name("value")
    is_bool = _type_text(block, node.child_by_field_name("type")) == "boolean" or (
        value is not None and TS_BOOL_VALUE.match(text_of(block, value)) is not None
    )
    return _lifecycle([text_of(block, name)]) if is_bool else []


# [L1] Rust Struct Fields, Function Parameters, And Let Bindings
def _rust_flags(block: ParsedBlock, node: TreeSitterNode) -> list[str]:
    if node.type not in {"field_declaration", "parameter", "let_declaration"}:
        return []
    name = node.child_by_field_name("name" if node.type == "field_declaration" else "pattern")
    value = node.child_by_field_name("value")
    is_bool = _type_text(block, node.child_by_field_name("type")) == "bool" or (
        value is not None and text_of(block, value) in BOOL_LITERALS
    )
    if name is None or name.type not in {"identifier", "field_identifier"} or not is_bool:
        return []
    return _lifecycle([text_of(block, name)])


# [L1] Swift Stored Properties, Local Properties, And Parameters
def _swift_flags(block: ParsedBlock, node: TreeSitterNode) -> list[str]:
    if node.type not in {"property_declaration", "parameter"}:
        return []
    names = [text_of(block, leaf) for leaf in _swift_name_leaves(node)]
    typed = [kid for kid in node.named_children if "type" in kid.type]
    has_bool_type = any(_type_text(block, kid) in {"Bool", "Bool?"} for kid in typed)
    has_bool_value = any(kid.type == "boolean_literal" for kid in node.named_children)
    return _lifecycle(names[-1:]) if has_bool_type or has_bool_value else []


# [L1] Go Struct Fields, Parameters, `var` Specs, And Short Declarations
def _go_flags(block: ParsedBlock, node: TreeSitterNode) -> list[str]:
    if node.type == "short_var_declaration":
        return _go_short_flags(block, node)
    if node.type not in {"field_declaration", "parameter_declaration", "var_spec"}:
        return []
    wanted = {"identifier", "field_identifier"}
    names = [text_of(block, kid) for kid in node.named_children if kid.type in wanted]
    value = node.child_by_field_name("value")
    is_bool = _type_text(block, node.child_by_field_name("type")) == "bool" or (
        value is not None and _all_bool_literals(block, value)
    )
    return _lifecycle(names) if is_bool else []


# [L2] `flag := true` style declarations
def _go_short_flags(block: ParsedBlock, node: TreeSitterNode) -> list[str]:
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left is None or right is None or not _all_bool_literals(block, right):
        return []
    return _lifecycle([text_of(block, kid) for kid in left.named_children])


# [L3] Name node of a TS parameter, declarator, field, or property signature
def _ts_name_node(node: TreeSitterNode) -> TreeSitterNode | None:
    if node.type in TS_PARAMS:
        return node.child_by_field_name("pattern")
    return node.child_by_field_name("property" if node.type == "field_definition" else "name")


# [L3] First element name of `const [flag, setFlag] = useState(...)`
def _use_state_name(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    if node.type != "variable_declarator":
        return None
    pattern = node.child_by_field_name("name")
    value = node.child_by_field_name("value")
    if pattern is None or value is None or pattern.type != "array_pattern":
        return None
    caller = value.child_by_field_name("function") if value.type == "call_expression" else None
    if caller is None or text_of(block, caller) not in {"useState", "React.useState"}:
        return None
    first = pattern.named_children[0] if pattern.named_children else None
    return None if first is None else text_of(block, first)


# [L3] Identifier leaves naming a Swift declaration (pattern child or direct identifiers)
def _swift_name_leaves(node: TreeSitterNode) -> list[TreeSitterNode]:
    if node.type == "parameter":
        return [kid for kid in node.named_children if kid.type == "simple_identifier"]
    pattern = node.child_by_field_name("name")
    if pattern is None:
        return []
    return [kid for kid in pattern.named_children if kid.type == "simple_identifier"]


# [L3] Every element of an expression list is true/false
def _all_bool_literals(block: ParsedBlock, node: TreeSitterNode) -> bool:
    parts = node.named_children or [node]
    return all(text_of(block, part) in BOOL_LITERALS for part in parts)


# [L3] Text Of A Type Annotation Without The Leading Colon
def _type_text(block: ParsedBlock, node: TreeSitterNode | None) -> str:
    return "" if node is None else text_of(block, node).lstrip(": ").strip()


# [L3] Keep Only Camel- Or Snake-Case Lifecycle-Named Entries
def _lifecycle(names: list[str]) -> list[str]:
    return [name for name in names if LIFECYCLE_NAME.match(CAMEL_BOUNDARY.sub("_", name).lower())]


FINDERS: dict[str, DeclFinder] = {
    "typescript": _ts_flags,
    "tsx": _ts_flags,
    "javascript": _ts_flags,
    "rust": _rust_flags,
    "swift": _swift_flags,
    "go": _go_flags,
}
