"""CANON-05 nesting roles: named nested functions, member scopes, and the GNU C elvis exception.

Each rule asks a role predicate. The per-language node names are the only data here; a language
missing from a role has no nodes in that role.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

from topdown.core.ts_node import TreeSitterNode

_JS_FUNCTIONS = frozenset({"function_declaration", "generator_function_declaration"})
_JS_CLASSES = frozenset({"class_declaration", "class"})

# Role NESTED_FN: a named function declaration (`def`, `fn`, `func`, `function`). Closures, lambdas,
# arrow functions, generator expressions and other anonymous function expressions are absent on
# purpose: they are values, not declarations.
# C is absent on purpose too: its only nested form is the GNU extension, which is rare, and
# tree-sitter-c reads a macro loop header such as `for_each_possible_cpu(cpu) {` as a nested
# function_definition. A language with no nodes here has the nested-fn rule off.
NESTED_FN_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"function_definition"}),
        "typescript": _JS_FUNCTIONS,
        "tsx": _JS_FUNCTIONS,
        "javascript": _JS_FUNCTIONS,
        "rust": frozenset({"function_item"}),
        "swift": frozenset({"function_declaration"}),
        # Go has no nested func declarations; a func literal is a closure.
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset({"function_declaration"}),
    }
)

# Role MEMBER_SCOPE: a type or module declared inside a function. Its functions are members of
# that scope (methods, struct fns), not nested functions of the enclosing function.
MEMBER_SCOPE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"class_definition"}),
        "typescript": _JS_CLASSES | {"abstract_class_declaration"},
        "tsx": _JS_CLASSES | {"abstract_class_declaration"},
        "javascript": _JS_CLASSES,
        "rust": frozenset({"impl_item", "trait_item", "mod_item"}),
        # Swift class_declaration also covers struct, enum, actor and extension.
        "swift": frozenset({"class_declaration", "protocol_declaration"}),
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset(
            {"struct_declaration", "enum_declaration", "union_declaration", "opaque_declaration"}
        ),
    }
)

# Role FUNCTION_VALUE: an anonymous function expression (closure, arrow, lambda, function
# expression). Its body is a function scope even when the expression is held directly by a type
# (a class field or property initializer), so a named declaration in it is not a method.
_JS_FUNCTION_VALUES = frozenset({"arrow_function", "function_expression"})
FUNCTION_VALUE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"lambda"}),
        "typescript": _JS_FUNCTION_VALUES,
        "tsx": _JS_FUNCTION_VALUES,
        "javascript": _JS_FUNCTION_VALUES,
        "rust": frozenset({"closure_expression"}),
        "swift": frozenset({"lambda_literal"}),
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset(),
    }
)

# Role DEPTH_CLOSURE: a closure that opens a nesting level. Only Swift and Rust count them; JS, TS
# and Python callbacks stay transparent (planner call), so those languages hold empty sets.
DEPTH_CLOSURE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset(),
        "typescript": frozenset(),
        "tsx": frozenset(),
        "javascript": frozenset(),
        "rust": frozenset({"closure_expression"}),
        "swift": frozenset({"lambda_literal"}),
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset(),
    }
)
# Wrapper nodes between a call and the closure argument it holds.
CLOSURE_ARGUMENT_WRAPPERS = frozenset(
    {"arguments", "value_argument", "value_arguments", "call_suffix", "annotated_lambda"}
)
_LAST_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")

# Role GROUPING: a parenthesised expression. Its single operand is the expression that counts, so a
# nested ternary hidden behind grouping parentheses is still nested.
GROUPING_NODE_TYPES = frozenset({"parenthesized_expression"})

# Per-language data for GROUPING: Swift has no parenthesized_expression. `(x)` parses as a
# tuple_expression with one unlabeled element, so that tuple is grouping. A tuple of two or more
# elements, or one labeled element (a value_argument), is a value and stays unwrapped.
SOLO_TUPLE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"swift": frozenset({"tuple_expression"})}
)

# Per-language exception (genuinely unique syntax): GNU C `a ?: b` is a conditional_expression
# with no `consequence` field. It is a fallback operator, not a ternary, so it neither nests nor
# is nested. The exception is keyed by language because Python's conditional_expression also
# names no consequence field, and must keep counting as a ternary. It also needs an error-free
# node: under a parse error the consequence may have been dropped from a real ternary.
GNU_ELVIS_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"c": frozenset({"conditional_expression"})}
)

# Role CFG_GATE: an attribute that compiles a declaration in or out by platform or feature
# (`#[cfg(unix)]`). A nested named function carrying one is a platform shim, not a helper to lift.
CFG_ATTRIBUTE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"attribute_item"})}
)
# Comments may sit between the attribute and its declaration (doc comments), so they do not break
# the run of attributes that precedes the declaration.
CFG_TRANSPARENT_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"line_comment", "block_comment"})}
)
CFG_ATTRIBUTE_PREFIX = "#[cfg("


# [L3] Role Test: A Named Function Declaration That Counts As A Nested Function In This Language
def is_nested_fn_decl(node: TreeSitterNode, language: str) -> bool:
    return node.type in NESTED_FN_NODES.get(language, frozenset())


# [L3] Role Test: A Named Function Declaration Gated By A `#[cfg(..)]` Attribute (A Platform Shim)
def is_cfg_gated_decl(node: TreeSitterNode, language: str) -> bool:
    attribute_types = CFG_ATTRIBUTE_NODES.get(language, frozenset())
    parent = node.parent
    if not attribute_types or parent is None:
        return False
    transparent = CFG_TRANSPARENT_NODES.get(language, frozenset())
    run: list[TreeSitterNode] = []
    for sibling in parent.named_children:
        if sibling.start_byte == node.start_byte and sibling.end_byte == node.end_byte:
            return any(
                (attribute.text or b"").decode("utf8", "replace").startswith(CFG_ATTRIBUTE_PREFIX)
                for attribute in run
            )
        if sibling.type in attribute_types:
            run.append(sibling)
        elif sibling.type not in transparent:
            run = []
    return False


# [L3] Role Test: A Type Or Module Declaration Whose Functions Are Members, Not Nested Functions
def is_member_scope(node: TreeSitterNode, language: str) -> bool:
    return node.type in MEMBER_SCOPE_NODES.get(language, frozenset())


# [L3] Role Test: An Anonymous Function Expression (Closure, Arrow, Lambda) That Opens A Body
def is_function_value(node: TreeSitterNode, language: str) -> bool:
    return node.type in FUNCTION_VALUE_NODES.get(language, frozenset())


# [L3] Role Test: A GNU `a ?: b` Fallback (Error-Free, No Consequence Field), Not A Ternary
# Decision: the error gate lives here, not in the ternary rule. An error-recovered node with no
# consequence is counted as a ternary, which may over-flag an elvis inside a parse error but never
# hides a real ternary. The gate is per node, so clean elvis nodes elsewhere stay exempt.
def is_gnu_elvis(node: TreeSitterNode, language: str) -> bool:
    if node.type not in GNU_ELVIS_NODES.get(language, frozenset()):
        return False
    return not node.has_error and node.child_by_field_name("consequence") is None


# [L3] Role Test: A Grouping Parenthesis Whose Single Operand Is The Expression That Counts
def is_grouping_paren(node: TreeSitterNode, language: str) -> bool:
    if node.type in GROUPING_NODE_TYPES:
        return True
    if node.type not in SOLO_TUPLE_NODES.get(language, frozenset()):
        return False
    elements = node.named_children
    return len(elements) == 1 and elements[0].type != "value_argument"


# [L3] Role Test: A Closure That Opens A Nesting Level In This Language (Swift And Rust Only)
def is_depth_closure(node: TreeSitterNode, language: str) -> bool:
    return node.type in DEPTH_CLOSURE_NODES.get(language, frozenset())


# [L2] Role Test: A Closure Passed To A Known UI Builder Call (GPUI `div().when(b, |d| ..)`)
def builder_call_closure(node: TreeSitterNode, builder_calls: frozenset[str]) -> bool:
    names = _closure_call_path(node)
    return bool(names) and names[-1] in builder_calls


# [L2] Role Test: A Closure Passed To A Framework Call That Requires It (Swift `Task { }`,
# GPUI `cx.spawn(..)`): it starts a fresh nesting scope, like a nested function
def framework_call_closure(node: TreeSitterNode, framework_calls: frozenset[str]) -> bool:
    names = _closure_call_path(node)
    return any(_matches_call(names, entry) for entry in framework_calls)


# [L3] Role Test: A Framework Call Entry Matches A Call Path. A Trailing `*` Is A Name Prefix
# (`on_*`); a dotted entry must match the trailing segments (`MainActor.run`); a plain name
# matches the last segment (`spawn` matches `cx.spawn` and `std::thread::spawn`)
def _matches_call(names: list[str], entry: str) -> bool:
    if entry.endswith("*"):
        return bool(names) and names[-1].startswith(entry[:-1])
    parts = entry.split(".")
    return names[-len(parts) :] == parts


# [L3] Role Test: The Identifier Path Of The Call That Takes A Closure (`cx.spawn` -> spawn,
# `Task.detached` -> Task, detached); Empty When The Closure Is Not A Call Argument
def _closure_call_path(node: TreeSitterNode) -> list[str]:
    call = node.parent
    while call is not None and call.type in CLOSURE_ARGUMENT_WRAPPERS:
        call = call.parent
    if call is None or call.type != "call_expression":
        return []
    callee = call.child_by_field_name("function")
    if callee is None and call.named_children:
        callee = call.named_children[0]
    if callee is None:
        return []
    return _LAST_IDENTIFIER.findall((callee.text or b"").decode("utf-8", errors="replace"))
