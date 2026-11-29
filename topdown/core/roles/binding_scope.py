"""Binding scope roles for the LLM-03 vague-name gate: the scope owner and the signature split.

A binding's scope owner is its nearest enclosing function, closure, lambda, or type body. A binding
with no owner is module-level and its scope runs to the end of the file. A signature binding sits
before its owner's statement body (a parameter); any other binding is a body binding (a local).
Grammar node names are data in the tables below; the rule asks only the role functions and never
branches on a language for this.
"""

from __future__ import annotations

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
