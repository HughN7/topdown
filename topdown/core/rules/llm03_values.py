"""LLM-03 naming by initializer: a binding its value names is exempt from the vague noun.

A binding is named by the value it is initialised with when that value builds a type of that name
(`info: DropInfo()`), calls an accessor (`item = cursor.item()`), or reflects a record (Zig
`info = @typeInfo(T)`). Go names by the constructor it calls or the type it builds, matched
case-insensitively (`http.HandlerFunc(...)`, `newTestHandler(t)`), and a `make([]byte, n)` buffer
names `data`. The tables are per-grammar data; the Go and Zig branches are each unique syntax.
"""

from __future__ import annotations

from topdown.core.models import ParsedBlock
from topdown.core.roles.binding_scope import bound_values, node_text, type_word
from topdown.core.roles.byte_buffers import BYTE_BUFFER_NOUNS, is_byte_buffer_type
from topdown.core.roles.loop_bindings import CALL_NODES, callee_node
from topdown.core.ts_node import TreeSitterNode

ACCESSOR_NAME = "item"
# Node types that build a value of a named type, mapped to the field naming that type (None: callee)
CONSTRUCTED_TYPE_FIELDS: dict[str, str | None] = {
    "call_expression": None,
    "call": None,
    "composite_literal": "type",  # Go `T{...}`
    "new_expression": "constructor",  # TypeScript `new T()`
    "struct_expression": "name",  # Rust `T { ... }`
}
# Zig reflection builtins, each with the record noun it returns (`info = @typeInfo(T).@"enum"`)
ZIG_REFLECTION_BUILTINS: dict[str, str] = {"@typeInfo": "info"}
# Languages that match a constructor or declared type by a case-insensitive substring, not a word
SUBSTRING_NAME_LANGUAGES = frozenset({"go"})


# [L0] Whether A Binding's Own Declared Type Names It (Go: the name appears in the type, any case)
def declared_names_binding(block: ParsedBlock, declared: str | None, name: str) -> bool:
    if block.spec.name not in SUBSTRING_NAME_LANGUAGES or declared is None:
        return False
    return name in declared.lower()


# [L1] Whether The Values A Binding Is Initialised With Name It (accessor, reflection, constructor)
def value_names_binding(block: ParsedBlock, node: TreeSitterNode, name: str) -> bool:
    values = bound_values(node)
    if name == ACCESSOR_NAME and any(_is_accessor_call(value) for value in values):
        return True
    if any(_reflected_record(value) == name for value in values):
        return True
    if block.spec.name in SUBSTRING_NAME_LANGUAGES:
        return _go_value_names(values, name)
    return name in (type_word(_constructed_type_text(value), constructed=True) for value in values)


# [L2] Go: a constructor or literal whose type contains the name, or a `make([]byte, n)` buffer
def _go_value_names(values: list[TreeSitterNode], name: str) -> bool:
    if name in BYTE_BUFFER_NOUNS and any(_is_byte_make(value) for value in values):
        return True
    return any(name in _go_constructed_text(value).lower() for value in values)


# [L3] Go `make(T, n)` whose first argument is a byte buffer type (`make([]byte, n)`)
def _is_byte_make(value: TreeSitterNode) -> bool:
    if value.type not in CALL_NODES or node_text(callee_node(value)) != "make":
        return False
    arguments = value.child_by_field_name("arguments")
    first = next(iter(arguments.named_children), None) if arguments is not None else None
    return first is not None and is_byte_buffer_type(node_text(first))


# [L3] Go: the final name a call names (`http.HandlerFunc(f)` -> HandlerFunc, `newTestHandler(t)`),
# or the type a composite literal builds
def _go_constructed_text(value: TreeSitterNode) -> str:
    if value.type == "composite_literal":
        return node_text(value.child_by_field_name("type"))
    if value.type not in CALL_NODES:
        return ""
    callee = callee_node(value)
    if callee is not None and callee.type == "selector_expression":
        return node_text(callee.child_by_field_name("field"))
    return node_text(callee)


# [L2] The record a Zig reflection builtin names, looking through field accesses on its result
def _reflected_record(value: TreeSitterNode) -> str | None:
    current: TreeSitterNode | None = value
    while current is not None and current.type == "field_expression":
        current = current.child_by_field_name("object")
    if current is None or current.type != "builtin_function":
        return None
    builtin = next(iter(current.named_children), None)
    return ZIG_REFLECTION_BUILTINS.get(node_text(builtin))


# [L3] Whether A Value Is A Method Call On A Receiver Named By ACCESSOR_NAME (`cursor.item()`)
def _is_accessor_call(value: TreeSitterNode) -> bool:
    if value.type not in CALL_NODES:
        return False
    receiver, dot, method = node_text(callee_node(value)).rpartition(".")
    return bool(dot) and bool(receiver) and method == ACCESSOR_NAME


# [L3] Source Text Of The Type A Constructor Call Or Literal Builds ("" when it builds none); a call
# builds a type only through a bare type name (`DropInfo(...)`), never a method (`file.Data()`)
def _constructed_type_text(value: TreeSitterNode) -> str:
    if value.type not in CONSTRUCTED_TYPE_FIELDS:
        return ""
    field = CONSTRUCTED_TYPE_FIELDS[value.type]
    if field is not None:
        return node_text(value.child_by_field_name(field))
    callee = node_text(callee_node(value))
    return "" if "." in callee else callee
