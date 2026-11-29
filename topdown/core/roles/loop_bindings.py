"""LOOP_BINDING role: names a loop head or an iterator closure binds (LLM-03 vague-name exemption).

A loop-scoped binding is one a loop head introduces: for-in/for-of targets, Python `for` and
comprehension targets, Rust `for pat in` and `while let` patterns, Swift `for x in`, Go
`for key, value := range`, the parameters of a closure passed to an iterator method (map,
filter, forEach, ForEach, ...), and a TypeScript element `const x = a[i]` in a C-style `for` body.
Function-level locals and returns are not loop-scoped. The data below names each grammar's node
types; the rule code asks only the role functions and never branches on a language for this
exemption.
"""

from __future__ import annotations

from topdown.core.ts_node import TreeSitterNode

# Loop head node type -> field holding the bound pattern. Keyed by language because Python and Swift
# both name their loop node `for_statement` (different fields). TypeScript, TSX and JavaScript share
# one grammar family, so they share one table.
_JS_LOOP_FIELDS = {"for_in_statement": "left"}
LOOP_TARGET_FIELDS: dict[str, dict[str, str]] = {
    "python": {"for_statement": "left", "for_in_clause": "left"},
    "typescript": _JS_LOOP_FIELDS,
    "tsx": _JS_LOOP_FIELDS,
    "javascript": _JS_LOOP_FIELDS,
    "rust": {"for_expression": "pattern"},
    "swift": {"for_statement": "item"},
    # Go `for key, value := range xs`: the range clause is a child of the for statement
    "go": {"range_clause": "left"},
}
# Rust `while let` puts its let_condition directly under the while; `if let` does not count
LOOP_CONDITION_OWNERS = frozenset({"while_expression"})
# Closure node types. Each grammar owns its own name, so the union needs no language key.
CLOSURE_NODES = frozenset(
    {
        "lambda",  # Python
        "arrow_function",  # TypeScript, TSX, JavaScript
        "function_expression",  # TypeScript, TSX, JavaScript
        "closure_expression",  # Rust
        "lambda_literal",  # Swift
    }
)
# Wrappers between a closure and its parameter nodes (Swift nests `lambda_parameter` in two levels)
PARAMETER_WRAPPERS = frozenset(
    {
        "formal_parameters",
        "lambda_parameters",
        "closure_parameters",
        "lambda_function_type_parameters",
        "lambda_function_type",
    }
)
CALL_NODES = frozenset({"call_expression", "call"})
# Wrappers between a call and a closure it receives as an argument (Swift trailing closures too)
ARGUMENT_WRAPPERS = frozenset(
    {"arguments", "argument_list", "value_arguments", "value_argument", "call_suffix"}
)
# SwiftUI `ForEach(items) { item in` iterates its data like an iterator method does
ITERATOR_METHODS = frozenset(
    {"map", "filter", "forEach", "flatMap", "compactMap", "reduce", "each", "ForEach"}
)
# Swift framework closures whose parameter is the continuation the framework hands over
CONTINUATION_CALLS = frozenset({"withCheckedContinuation", "withCheckedThrowingContinuation"})
# C-style `for (init; test; update)` loops: their body walks an index, so an element bound there
# is a loop binding (TypeScript and JavaScript; the for-in and for-of loops are not indexed)
INDEXED_LOOP_NODES = frozenset({"for_statement"})


# [L1] Whether A Node Is A Loop Head Of This Language That Binds A Pattern (role LOOP_BINDING)
def is_loop_head(language: str, node: TreeSitterNode) -> bool:
    return node.type in LOOP_TARGET_FIELDS.get(language, {})


# [L1] The Pattern A Loop Head Binds (for-in/for-of target, Python for/comprehension target, ...)
def loop_target(language: str, node: TreeSitterNode) -> TreeSitterNode | None:
    field = LOOP_TARGET_FIELDS.get(language, {}).get(node.type)
    return None if field is None else node.child_by_field_name(field)


# [L1] Whether A Rust let_condition Is The Condition Of A While Loop (`while let`, not `if let`)
def is_loop_let_condition(condition: TreeSitterNode) -> bool:
    owner = condition.parent
    return owner is not None and owner.type in LOOP_CONDITION_OWNERS


# [L2] The Closure Whose Parameter List (Or Single Parameter Node) `node` Sits In, Else None
def closure_of_params(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type in PARAMETER_WRAPPERS:
        current = current.parent
    return current if current is not None and current.type in CLOSURE_NODES else None


# [L1] Whether A Closure Is Passed As An Argument To An Iterator Method (map, filter, forEach, ...)
def is_iterator_closure(closure: TreeSitterNode | None) -> bool:
    if closure is None or closure.type not in CLOSURE_NODES:
        return False
    return _receiving_method_name(closure) in ITERATOR_METHODS


# [L1] Whether A Closure Is Passed To A Swift Continuation Call (its parameter is the continuation)
def is_continuation_closure(closure: TreeSitterNode | None) -> bool:
    if closure is None or closure.type not in CLOSURE_NODES:
        return False
    return _receiving_method_name(closure) in CONTINUATION_CALLS


# [L1] Whether A Variable Declarator Takes One Indexed Element Inside A C-Style Loop Body
# (`const item = this._items[index]` in `for (...; ...; ...) { }`)
def is_indexed_loop_element(declarator: TreeSitterNode) -> bool:
    value = declarator.child_by_field_name("value")
    if value is None or value.type != "subscript_expression":
        return False
    current = declarator.parent
    while current is not None:
        body = current.child_by_field_name("body") if current.type in INDEXED_LOOP_NODES else None
        if body is not None and body.start_byte <= declarator.start_byte < body.end_byte:
            return True
        current = current.parent
    return False


# [L2] Last Segment Of The Callee Of The Call That Directly Receives A Closure Argument
def _receiving_method_name(closure: TreeSitterNode) -> str | None:
    owner = closure.parent
    while owner is not None and owner.type in ARGUMENT_WRAPPERS:
        owner = owner.parent
    if owner is None or owner.type not in CALL_NODES:
        return None
    callee = callee_node(owner)
    if callee is None:
        return None
    return (callee.text or b"").decode("utf-8", errors="replace").rsplit(".", 1)[-1].strip()


# [L3] The Callee Expression Of A Call Node (its `function` field, else its first named child)
def callee_node(call: TreeSitterNode) -> TreeSitterNode | None:
    callee = call.child_by_field_name("function")
    return callee if callee is not None else next(iter(call.named_children), None)
