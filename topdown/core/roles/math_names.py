"""MATH_SCOPE role: one-letter coordinate names (x, y, z, w, u, v) exempt inside math-shaped scopes.

A binding named in MATH_NAMES is exempt when its own declared type is numeric, when every typed
parameter of its enclosing function is numeric (and there is at least one), or when an enclosing
function or type name has a vector, point, matrix, coordinate, pixel, color, rect, size or transform
word (`Vec3`, `transformPoint`, `GLMatrix`). Loop indexes (i, j, k) are not in MATH_NAMES, so they
stay flagged, and so does `x` in a non-math function. Numeric spellings and the function, owner and
parameter node kinds are per-grammar data below; the rule asks only is_math_scope.
"""

from __future__ import annotations

import re

from topdown.core.roles.binding_scope import declared_text, declaring_node, node_text
from topdown.core.ts_node import TreeSitterNode

MATH_NAMES = frozenset({"x", "y", "z", "w", "u", "v"})
# Name words that make a function or type math-shaped. A name word must equal one of these (or a
# listed plural or inflection): `pointer` and `rectify` start with a math word but are not one.
MATH_WORDS = frozenset(
    {
        "vec",
        "mat",
        "vector",
        "vectors",
        "point",
        "points",
        "matrix",
        "matrices",
        "matrixes",
        "coord",
        "coords",
        "coordinate",
        "coordinates",
        "pixel",
        "pixels",
        "color",
        "colors",
        "colour",
        "colours",
        "rect",
        "rects",
        "rectangle",
        "rectangles",
        "size",
        "sizes",
        "transform",
        "transforms",
        "transformed",
        "transformation",
        "transformations",
    }
)
# Camel and snake case words, with digits split off (`Vec3` -> Vec, 3; `GLMatrix` -> GL, Matrix)
NAME_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
# A declared type that is one scalar, past its references, pointers and qualifiers (`*const f32`,
# `unsigned long int`, `Double?`). Slices, arrays and generics (`[]u32`, `Vec<i32>`) do not match
SCALAR_TYPE = re.compile(
    r"[\s:&*?!]*(?:(?:const|mut|volatile|unsigned|signed|long|short)\s+)*([A-Za-z_]\w*)[\s?!]*"
)

_TS_NUMERIC = re.compile(r"number|bigint")
NUMERIC_TYPES: dict[str, re.Pattern[str]] = {
    "python": re.compile(r"float|int|complex"),
    "typescript": _TS_NUMERIC,
    "tsx": _TS_NUMERIC,
    "javascript": _TS_NUMERIC,
    "rust": re.compile(r"[iu](?:8|16|32|64|128|size)|f(?:32|64)"),
    "swift": re.compile(r"U?Int(?:8|16|32|64)?|Float(?:80)?|Double|CGFloat"),
    "go": re.compile(r"u?int(?:8|16|32|64)?|uintptr|float(?:32|64)|complex(?:64|128)"),
    "c": re.compile(r"u?int\d*_t|size_t|ssize_t|ptrdiff_t|float|double|long|short|int"),
    "zig": re.compile(r"[iu]\d+|[iu]size|f\d+|comptime_(?:float|int)"),
}
# Parameter declarations whose declared type is read (an untyped parameter reads as no type)
_TS_PARAMETERS = frozenset({"required_parameter", "optional_parameter"})
PARAMETER_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset({"typed_parameter", "typed_default_parameter", "default_parameter"}),
    "typescript": _TS_PARAMETERS,
    "tsx": _TS_PARAMETERS,
    "javascript": _TS_PARAMETERS,
    "rust": frozenset({"parameter"}),
    "swift": frozenset({"parameter"}),
    "go": frozenset({"parameter_declaration", "variadic_parameter_declaration"}),
    "c": frozenset({"parameter_declaration"}),
    "zig": frozenset({"parameter"}),
}
# Wrappers a parameter list may sit under (a C parameter list hangs off its declarators)
PARAMETER_CONTAINERS = frozenset(
    {
        "parameters",
        "parameter_list",
        "formal_parameters",
        "function_declarator",
        "pointer_declarator",
    }
)
_TS_FUNCTIONS = frozenset(
    {
        "function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
        "generator_function_declaration",
    }
)
FUNCTION_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset({"function_definition"}),
    "typescript": _TS_FUNCTIONS,
    "tsx": _TS_FUNCTIONS,
    "javascript": _TS_FUNCTIONS,
    "rust": frozenset({"function_item"}),
    "swift": frozenset({"function_declaration", "init_declaration"}),
    "go": frozenset({"function_declaration", "method_declaration", "func_literal"}),
    "c": frozenset({"function_definition"}),
    "zig": frozenset({"function_declaration"}),
}
# Named scope owners whose names count: functions and the types (classes, impls) around them
_TS_OWNERS = frozenset(
    {
        "function_declaration",
        "generator_function_declaration",
        "method_definition",
        "class_declaration",
    }
)
OWNER_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset({"function_definition", "class_definition"}),
    "typescript": _TS_OWNERS,
    "tsx": _TS_OWNERS,
    "javascript": _TS_OWNERS,
    "rust": frozenset({"function_item", "impl_item", "trait_item", "struct_item"}),
    "swift": frozenset({"function_declaration", "class_declaration", "protocol_declaration"}),
    "go": frozenset({"function_declaration", "method_declaration"}),
    "c": frozenset({"function_definition"}),
    "zig": frozenset({"function_declaration", "struct_declaration", "union_declaration"}),
}
# Fields naming an owner, where they differ from `name`: a Rust impl names the type it is for, and a
# Go method names its receiver type as well as itself
OWNER_NAME_FIELDS: dict[str, tuple[str, ...]] = {
    "impl_item": ("type",),
    "method_declaration": ("name", "receiver"),
}
DEFAULT_NAME_FIELDS = ("name",)


# [L0] Whether A Binding Is A Coordinate Name In A Math-Shaped Scope (role MATH_SCOPE)
def is_math_scope(language: str, node: TreeSitterNode) -> bool:
    if is_numeric_type(language, _binding_type_text(language, node)):
        return True
    function = _enclosing(node, FUNCTION_TYPES.get(language, frozenset()))
    if function is not None and _numeric_parameters(language, function):
        return True
    return any(_is_math_name(text) for text in _owner_names(language, node))


# [L1] Declared Type Text Of The Binding Itself: its declaration, or its parameter declaration
def _binding_type_text(language: str, node: TreeSitterNode) -> str:
    declared = declared_text(node)
    if declared is not None:
        return declared
    owner = declaring_node(node)
    if owner is not None and owner.type in PARAMETER_TYPES.get(language, frozenset()):
        return _parameter_type_text(owner)
    return ""


# [L1] Whether The Enclosing Function Has Typed Parameters, All Of Them Numeric (at least one)
def _numeric_parameters(language: str, function: TreeSitterNode) -> bool:
    texts = [_parameter_type_text(param) for param in _parameter_nodes(language, function)]
    typed = [text for text in texts if text.strip()]
    return bool(typed) and all(is_numeric_type(language, text) for text in typed)


# [L2] Parameter Declarations Of A Function, Without Its Receiver Or Its Body (top level only)
def _parameter_nodes(language: str, function: TreeSitterNode) -> list[TreeSitterNode]:
    param_types = PARAMETER_TYPES.get(language, frozenset())
    receiver = function.child_by_field_name("receiver")
    found: list[TreeSitterNode] = []
    pending = [function]
    while pending:
        kids = [kid for kid in pending.pop().named_children if not _is_node(kid, receiver)]
        found.extend(kid for kid in kids if kid.type in param_types)
        pending.extend(kid for kid in kids if kid.type in PARAMETER_CONTAINERS)
    return found


# [L2] Declared Type Of One Parameter: its `type` field, a type annotation, else the text after `:`
def _parameter_type_text(param: TreeSitterNode) -> str:
    declared = param.child_by_field_name("type")
    if declared is None:
        annotations = [kid for kid in param.named_children if kid.type == "type_annotation"]
        declared = annotations[0] if annotations else None
    if declared is not None:
        return node_text(declared)
    _, colon, after = node_text(param).partition(":")
    return after if colon else ""


# [L2] Whether A Declared Type Is One Numeric Scalar Of This Language (a default value is not part)
def is_numeric_type(language: str, declared: str) -> bool:
    pattern = NUMERIC_TYPES.get(language)
    match = SCALAR_TYPE.fullmatch(declared.split("=", 1)[0])
    name = match.group(1) if match is not None else ""
    return pattern is not None and pattern.fullmatch(name) is not None


# [L3] Whether A Node Is The Given One (same start byte; skips a Go method's receiver list)
def _is_node(node: TreeSitterNode, other: TreeSitterNode | None) -> bool:
    return other is not None and node.start_byte == other.start_byte


# [L1] The Nearest Ancestor Of A Node With One Of The Given Types, Or None
def _enclosing(node: TreeSitterNode, types: frozenset[str]) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type not in types:
        current = current.parent
    return current


# [L1] Names Of Every Named Owner Around A Node (functions, classes, impls), Innermost First
def _owner_names(language: str, node: TreeSitterNode) -> list[str]:
    owner_types = OWNER_TYPES.get(language, frozenset())
    names: list[str] = []
    current = node.parent
    while current is not None:
        if current.type in owner_types:
            names.extend(_owner_name_texts(current))
        current = current.parent
    return names


# [L2] Source Text Of An Owner's Name Fields; C and Zig owners carry their name elsewhere
def _owner_name_texts(owner: TreeSitterNode) -> list[str]:
    fields = OWNER_NAME_FIELDS.get(owner.type, DEFAULT_NAME_FIELDS)
    texts = [node_text(owner.child_by_field_name(field)) for field in fields]
    found = [text for text in texts if text]
    if found:
        return found
    if owner.type == "function_definition":
        return [_declarator_name(owner)]
    parent = owner.parent
    if parent is not None and parent.type == "variable_declaration":
        # Zig `const Vec3 = struct { ... }`: the container is named by its declaration
        return [node_text(kid) for kid in parent.named_children if kid.type == "identifier"][:1]
    return []


# [L3] The Identifier At The End Of A C Declarator Chain (`double *scale(...)` -> scale)
def _declarator_name(owner: TreeSitterNode) -> str:
    current = owner.child_by_field_name("declarator")
    while current is not None and current.type != "identifier":
        current = current.child_by_field_name("declarator")
    return node_text(current)


# [L1] Whether A Name Has A Math Word: one of its camel, Pascal or snake case words is in MATH_WORDS
def _is_math_name(text: str) -> bool:
    return any(word.lower() in MATH_WORDS for word in NAME_WORD.findall(text))
