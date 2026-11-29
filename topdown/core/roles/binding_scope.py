"""Binding roles for the LLM-03 vague-name gate: the scope owner, the signature split and the value.

A binding's scope owner is its nearest enclosing function, closure, lambda, or type body. A binding
with no owner is module-level and its scope runs to the end of the file. A signature binding sits
before its owner's statement body (a parameter); any other binding is a body binding (a local).
Grammar node names are data in the tables below; the rule asks only the role functions and never
branches on a language for this.
"""

from __future__ import annotations

import re

from topdown.core.ts_node import TreeSitterNode

_JS_SCOPE_OWNERS = frozenset(
    {
        "function_declaration",
        "function_expression",
        "function",
        "generator_function",
        "generator_function_declaration",
        "arrow_function",
        "method_definition",
        "class_declaration",
        "class",
    }
)
# Scope owner node types per grammar: functions, closures and lambdas, and type or class bodies
SCOPE_OWNER_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset({"function_definition", "lambda", "class_definition"}),
    "typescript": _JS_SCOPE_OWNERS,
    "tsx": _JS_SCOPE_OWNERS,
    "javascript": _JS_SCOPE_OWNERS,
    "rust": frozenset({"function_item", "closure_expression", "impl_item", "trait_item"}),
    "swift": frozenset(
        {
            "function_declaration",
            "init_declaration",
            "deinit_declaration",
            "subscript_declaration",
            "lambda_literal",
            "class_declaration",
            "protocol_declaration",
        }
    ),
    "go": frozenset({"function_declaration", "method_declaration", "func_literal"}),
    "c": frozenset({"function_definition"}),
    "zig": frozenset(
        {"function_declaration", "struct_declaration", "enum_declaration", "union_declaration"}
    ),
}
# Statement-body node types a scope owner holds when its grammar gives the body no `body` field
BODY_CHILD_TYPES = frozenset(
    {"block", "statement_block", "compound_statement", "function_body", "statements"}
)
# Declaration node types that hold a binding's initializer as a child (union over the grammars)
VALUE_DECLARATION_TYPES = frozenset(
    {
        "assignment",
        "named_expression",
        "variable_declaration",
        "variable_declarator",
        "let_declaration",
        "property_declaration",
        "var_spec",
        "short_var_declaration",
        "const_item",
        "static_item",
    }
)
# Wrapper that Go puts around a declaration's value and name lists
VALUE_LIST_TYPE = "expression_list"
# Declarator wrappers between a binding and its declaration (C `*name`, `name[n]`, `name = value`)
DECLARATOR_WRAPPERS = frozenset(
    {"pointer_declarator", "array_declarator", "init_declarator", "parenthesized_declarator"}
)
INDIRECT_DECLARATORS = frozenset({"pointer_declarator", "array_declarator"})
# A declared type's final identifier: an optional `mut`/`const` or C tag keyword, a qualifier path,
# the name, and optional generic arguments (`IWaitUntilData<T>`)
TYPE_WORD = re.compile(
    r"[\s:&*?!]*(?:(?:mut|const|struct|union|enum)\s+)?(?:\w+(?:\.|::))*(\w+)\s*(?:<.*>)?[\s?!]*"
)
CAMEL_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+|[0-9]+")
# A TypeScript interface's `I` prefix (`IWaitUntilData`) is not part of its noun
INTERFACE_PREFIX = re.compile(r"^I(?=[A-Z])")


# [L1] The Nearest Enclosing Scope Owner Of A Node, Or None When It Is Module-Level
def enclosing_scope(language: str, node: TreeSitterNode) -> TreeSitterNode | None:
    owner_types = SCOPE_OWNER_TYPES.get(language, frozenset())
    current = node.parent
    while current is not None and current.type not in owner_types:
        current = current.parent
    return current


# [L1] Whether A Binding Sits In Its Owner's Signature (before the body), So It Is A Parameter
def is_signature_binding(owner: TreeSitterNode, node: TreeSitterNode) -> bool:
    body = scope_body(owner)
    return body is not None and node.start_byte < body.start_byte


# [L2] The Statement Body Of A Scope Owner: Its `body` Field, Else A Statement-Body Child
def scope_body(owner: TreeSitterNode) -> TreeSitterNode | None:
    body = owner.child_by_field_name("body")
    if body is not None:
        return body
    return next((kid for kid in owner.named_children if kid.type in BODY_CHILD_TYPES), None)


# [L1] The Value Nodes A Binding Is Initialised With: Named Children Of Its Declaration (Go lists
# flattened); the declaration is the binding's parent, or its grandparent (Swift pattern, Go list)
def bound_values(node: TreeSitterNode) -> list[TreeSitterNode]:
    parent = node.parent
    grandparent = parent.parent if parent is not None else None
    declarations = [kin for kin in (parent, grandparent) if kin is not None]
    owner = next((kin for kin in declarations if kin.type in VALUE_DECLARATION_TYPES), None)
    if owner is None:
        return []
    values: list[TreeSitterNode] = []
    for child in owner.named_children:
        values.extend(child.named_children if child.type == VALUE_LIST_TYPE else [child])
    return values


# [L1] Whether A Binding Is A Pointer Or An Array: an indirect declarator wrapper sits above it
def is_indirect_binding(node: TreeSitterNode) -> bool:
    current = node.parent
    while current is not None and current.type in DECLARATOR_WRAPPERS:
        if current.type in INDIRECT_DECLARATORS:
            return True
        current = current.parent
    return False


# [L2] Declared Type Text Of A Binding: `type` field or `type_annotation` child of its declaring
# node, else of the node around that
def declared_text(node: TreeSitterNode) -> str | None:
    owner = declaring_node(node)
    grandparent = owner.parent if owner is not None else None
    for kin in (owner, grandparent):
        if kin is None:
            continue
        declared = kin.child_by_field_name("type")
        if declared is None:
            declared = next(
                (child for child in kin.named_children if child.type == "type_annotation"), None
            )
        if declared is not None:
            return node_text(declared)
    return None


# [L3] The Nearest Ancestor Of A Binding That Is Not A Declarator Wrapper (C `*data = v` sits in a
# declaration two levels up)
def declaring_node(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type in DECLARATOR_WRAPPERS:
        current = current.parent
    return current


# [L2] Lower-Cased Last Word Of A Type's Final Identifier (`http.Handler` -> handler, `struct
# assoc_array_walk_result` -> result); constructed types must be capitalised (a constructor)
def type_word(text: str | None, *, constructed: bool = False) -> str | None:
    match = None if text is None else TYPE_WORD.fullmatch(text.strip())
    if match is None or (constructed and not match.group(1)[:1].isupper()):
        return None
    noun = INTERFACE_PREFIX.sub("", match.group(1))
    words = CAMEL_WORD.findall(noun)
    return (words[-1] if words else noun).lower()


# [L3] Source Text Of A Node ("" when absent)
def node_text(node: TreeSitterNode | None) -> str:
    return "" if node is None else (node.text or b"").decode("utf-8", errors="replace")
