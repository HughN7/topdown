"""Declarative language grammar specifications (pure; no filesystem access)."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass

_JS_IO = ("node:fs", "fs", "node:http", "node:https", "axios", "pg", "mysql2")
_JS_CONTROL = frozenset(
    {
        "if_statement",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "switch_statement",
        "try_statement",
    }
)
_JS_SHORTHAND = frozenset(
    {"shorthand_property_identifier", "shorthand_property_identifier_pattern"}
)
_TS_PARAMS = frozenset(
    {
        "required_parameter",
        "optional_parameter",
        "identifier",
        "assignment_pattern",
        "rest_pattern",
        "object_pattern",
        "array_pattern",
    }
)
_JS_PARAMS = frozenset(
    {"identifier", "assignment_pattern", "rest_pattern", "object_pattern", "array_pattern"}
)


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    extensions: tuple[str, ...]
    function_nodes: frozenset[str]
    wrapper_nodes: frozenset[str]
    container_nodes: frozenset[str]
    call_nodes: frozenset[str]
    control_nodes: frozenset[str]
    import_nodes: frozenset[str]
    comment_nodes: frozenset[str]
    default_io_imports: tuple[str, ...]
    supports_top_level_const_arrows: bool = False
    param_nodes: frozenset[str] = frozenset()
    shorthand_nodes: frozenset[str] = frozenset()
    member_key_fields: frozenset[str] = frozenset()
    # Anonymous `export default function () {}` forms: units named `default`, only in that slot.
    default_export_nodes: frozenset[str] = frozenset()


_JS_COMMON: dict[str, object] = {
    "function_nodes": frozenset(
        {
            "function_declaration",
            "generator_function_declaration",
            "generator_function",
            "method_definition",
        }
    ),
    "wrapper_nodes": frozenset({"export_statement"}),
    "container_nodes": frozenset(
        {"class_declaration", "abstract_class_declaration", "class", "class_body"}
    ),
    "default_export_nodes": frozenset({"function_expression"}),
    "call_nodes": frozenset({"call_expression"}),
    "control_nodes": _JS_CONTROL,
    "import_nodes": frozenset({"import_statement", "export_statement"}),
    "comment_nodes": frozenset({"comment"}),
    "default_io_imports": _JS_IO,
    "supports_top_level_const_arrows": True,
    "shorthand_nodes": _JS_SHORTHAND,
    "member_key_fields": frozenset({"key", "property"}),
}


_PYTHON = LanguageSpec(
    name="python",
    extensions=(".py",),
    function_nodes=frozenset({"function_definition"}),
    wrapper_nodes=frozenset({"decorated_definition"}),
    container_nodes=frozenset({"class_definition", "block"}),
    call_nodes=frozenset({"call"}),
    control_nodes=frozenset(
        {
            "if_statement",
            "for_statement",
            "while_statement",
            "with_statement",
            "try_statement",
            "match_statement",
        }
    ),
    import_nodes=frozenset({"import_statement", "import_from_statement"}),
    comment_nodes=frozenset({"comment"}),
    default_io_imports=(
        "httpx",
        "requests",
        "urllib",
        "sqlite3",
        "psycopg",
        "pathlib",
        "subprocess",
        "socket",
        "importlib.metadata",
        "importlib.util",
        "importlib.resources",
    ),
    param_nodes=frozenset(
        {
            "identifier",
            "typed_parameter",
            "default_parameter",
            "typed_default_parameter",
            "list_splat_pattern",
            "dictionary_splat_pattern",
            "positional_separator",
            "keyword_separator",
        }
    ),
    member_key_fields=frozenset({"attribute", "keyword_argument.name"}),
)

_RUST = LanguageSpec(
    name="rust",
    extensions=(".rs",),
    function_nodes=frozenset({"function_item"}),
    wrapper_nodes=frozenset(),
    container_nodes=frozenset({"impl_item", "trait_item", "declaration_list", "mod_item"}),
    call_nodes=frozenset({"call_expression"}),
    control_nodes=frozenset(
        {
            "if_expression",
            "for_expression",
            "while_expression",
            "loop_expression",
            "match_expression",
        }
    ),
    import_nodes=frozenset({"use_declaration"}),
    comment_nodes=frozenset({"line_comment", "block_comment"}),
    default_io_imports=("std::fs", "std::net", "reqwest", "tokio::fs", "tokio::net", "sqlx"),
    param_nodes=frozenset({"parameter", "self_parameter"}),
    shorthand_nodes=frozenset({"shorthand_field_initializer", "shorthand_field_identifier"}),
    member_key_fields=frozenset({"type", "field"}),
)

# Swift grammar: a computed property or subscript body is a computed_property node (explicit
# get/set sit inside it), so it is the unit. property_declaration and subscript_declaration only
# wrap it; wrapping subscripts avoids a false nested-fn on their body.
_SWIFT = LanguageSpec(
    name="swift",
    extensions=(".swift",),
    function_nodes=frozenset(
        {"function_declaration", "computed_property", "init_declaration", "deinit_declaration"}
    ),
    wrapper_nodes=frozenset({"property_declaration", "subscript_declaration"}),
    container_nodes=frozenset(
        {
            "class_declaration",
            "class_body",
            "enum_class_body",
            "protocol_declaration",
            "protocol_body",
        }
    ),
    call_nodes=frozenset({"call_expression"}),
    control_nodes=frozenset(
        {"if_statement", "for_statement", "while_statement", "switch_statement", "do_statement"}
    ),
    import_nodes=frozenset({"import_declaration"}),
    comment_nodes=frozenset({"comment", "multiline_comment"}),
    default_io_imports=("SwiftData", "CoreData", "Network", "Foundation.FileManager"),
    param_nodes=frozenset({"parameter"}),
    member_key_fields=frozenset({"suffix"}),
)

_GO = LanguageSpec(
    name="go",
    extensions=(".go",),
    function_nodes=frozenset({"function_declaration", "method_declaration"}),
    wrapper_nodes=frozenset(),
    container_nodes=frozenset(),
    call_nodes=frozenset({"call_expression"}),
    control_nodes=frozenset(
        {
            "if_statement",
            "for_statement",
            "expression_switch_statement",
            "type_switch_statement",
            "select_statement",
        }
    ),
    import_nodes=frozenset({"import_spec"}),
    comment_nodes=frozenset({"comment"}),
    default_io_imports=("net/http", "os", "database/sql", "net"),
    param_nodes=frozenset({"parameter_declaration", "variadic_parameter_declaration"}),
    member_key_fields=frozenset({"field"}),
)

# C grammar (tree-sitter-language-pack): a function's name and parameter list sit inside its
# declarator chain (see `ir/c_declarators.py`); `function_definition` is the only unit.
_C = LanguageSpec(
    name="c",
    extensions=(".c", ".h"),
    function_nodes=frozenset({"function_definition"}),
    wrapper_nodes=frozenset(),
    container_nodes=frozenset(),
    call_nodes=frozenset({"call_expression"}),
    control_nodes=frozenset(
        {
            "if_statement",
            "for_statement",
            "while_statement",
            "do_statement",
            "switch_statement",
        }
    ),
    import_nodes=frozenset({"preproc_include"}),
    comment_nodes=frozenset({"comment"}),
    default_io_imports=("stdio.h", "sys/socket.h", "fcntl.h", "unistd.h"),
    param_nodes=frozenset({"parameter_declaration", "variadic_parameter"}),
    member_key_fields=frozenset({"field"}),
)

# Zig grammar (tree-sitter-language-pack): a `fn` is a `function_declaration` whose parameters are
# direct `parameter` children; every `struct`/`enum`/`union`/`opaque` body is a container (an
# ordering domain), and the file itself is the top-level one. `test_declaration` is no function.
_ZIG = LanguageSpec(
    name="zig",
    extensions=(".zig",),
    function_nodes=frozenset({"function_declaration"}),
    wrapper_nodes=frozenset({"variable_declaration"}),
    container_nodes=frozenset(
        {"struct_declaration", "enum_declaration", "union_declaration", "opaque_declaration"}
    ),
    call_nodes=frozenset({"call_expression"}),
    control_nodes=frozenset(
        {
            "if_statement",
            "if_expression",
            "for_statement",
            "while_statement",
            "switch_expression",
            "labeled_statement",
        }
    ),
    import_nodes=frozenset({"builtin_function"}),
    comment_nodes=frozenset({"comment"}),
    default_io_imports=("std.fs", "std.net", "std.process", "std.time"),
    param_nodes=frozenset({"parameter"}),
)

LANGUAGE_SPECS: tuple[LanguageSpec, ...] = (
    _PYTHON,
    LanguageSpec(name="typescript", extensions=(".ts",), param_nodes=_TS_PARAMS, **_JS_COMMON),
    LanguageSpec(name="tsx", extensions=(".tsx",), param_nodes=_TS_PARAMS, **_JS_COMMON),
    LanguageSpec(
        name="javascript",
        extensions=(".js", ".jsx", ".mjs", ".cjs"),
        param_nodes=_JS_PARAMS,
        **_JS_COMMON,
    ),
    _RUST,
    _SWIFT,
    _GO,
    _C,
    _ZIG,
)


# [L3] Each File Extension Mapped To The Language Spec That Claims It
def _extension_map(specs: tuple[LanguageSpec, ...]) -> dict[str, LanguageSpec]:
    by_extension: dict[str, LanguageSpec] = {}
    for spec in specs:
        for ext in spec.extensions:
            by_extension[ext] = spec
    return by_extension


EXTENSION_TO_SPEC: dict[str, LanguageSpec] = _extension_map(LANGUAGE_SPECS)
NAME_TO_SPEC: dict[str, LanguageSpec] = {spec.name: spec for spec in LANGUAGE_SPECS}
SVELTE_PARTIAL_SCOPE = "svelte-script-only: markup/CSS/runes not analyzed"
NOT_STATICALLY_PROVEN: tuple[str, ...] = (
    "async freshness",
    "resource teardown",
    "runtime/framework scheduling",
    "cross-file state ownership",
)


# [L0] Resolve Spec By File Suffix
def spec_for_path(file_path: str) -> LanguageSpec | None:
    return EXTENSION_TO_SPEC.get(_suffix_of(file_path))


# [L0] Resolve Spec By Language Name
def spec_for_language(lang_name: str) -> LanguageSpec | None:
    return NAME_TO_SPEC.get(lang_name.lower())


# [L0] Detect Svelte Component Path
def is_svelte_path(file_path: str) -> bool:
    return _suffix_of(file_path) == ".svelte"


# [L3] Import Target Equals Or Lies Under An I/O Module (`.`, `/`, `::` Separated Prefix Match)
def matches_io_import(target: str, banned_io: tuple[str, ...]) -> bool:
    return any(
        target == prefix or target.startswith((f"{prefix}.", f"{prefix}/", f"{prefix}::"))
        for prefix in banned_io
    )


# [L3] Lowercased Suffix Of A Path String
def _suffix_of(file_path: str) -> str:
    return posixpath.splitext(posixpath.basename(file_path.replace("\\", "/")))[1].lower()
