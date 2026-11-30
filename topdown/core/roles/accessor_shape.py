"""The structural shape of an accessor (a getter): ONE value expression and nothing else.

A body of one `return <expr>` (Swift and Rust also allow the bare expression: Swift's implicit
return, Rust's tail), or an expression-bodied arrow, holds no assignment of any kind (with or
without `self.`), no `++`/`--`, and no call of a mutating method such as `.append(` or `.set(`. A
Swift computed property is judged by its getter alone, so `set { _x = newValue }` and
`set { self._x = newValue }` read the same. Whether the calls inside reach only other accessors of
the type is the graph's question (member_exemptions.accessor_keys), not this module's.
A Swift `&x` (inout) argument counts as a write. Known limit, left to agent and audit review: Rust
interior-mutability calls (`.replace(`, `.take(`, `.fetch_add(`, `bump(&self.x)`) and a custom
mutating method on a stored property are not recognised; the deny-list is not grown to chase them.
"""

from __future__ import annotations

import re

from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.members import (
    NO_VALUE_RETURN_TYPES,
    declared_return_type,
    has_mutable_receiver,
    has_only_receiver_parameters,
    is_computed_property,
)
from topdown.core.ts_node import TreeSitterNode

# Role IMPLICIT_VALUE_LANGUAGES: a lone expression is the return value (Swift, Rust tail).
IMPLICIT_VALUE_LANGUAGES: frozenset[str] = frozenset({"swift", "rust"})

# Role STATEMENT_CONTAINERS: body nodes that wrap statements; any other body is itself the value.
STATEMENT_CONTAINERS: frozenset[str] = frozenset(
    {"block", "statement_block", "function_body", "statements", "computed_getter"}
)

# Role NON_VALUE_STATEMENTS: a lone statement of these kinds hands back nothing.
NON_VALUE_STATEMENTS: frozenset[str] = frozenset(
    {"expression_statement", "let_declaration", "property_declaration"}
)

# Role IGNORED_BODY_NODES: children of a body that are not statements.
IGNORED_BODY_NODES: frozenset[str] = frozenset(
    {"comment", "line_comment", "block_comment", "multiline_comment", "getter_specifier"}
)

# Role MUTATOR_METHODS: method names that change the receiver they are called on.
MUTATOR_METHODS: tuple[str, ...] = (
    "set append push push_back push_front push_str insert remove removeLast removeFirst removeAll"
    " pop popLast clear extend truncate toggle swap sort reverse drain retain dedup"
).split()
MUTATOR_CALL = re.compile(r"\.\s*(?:" + "|".join(MUTATOR_METHODS) + r")\s*[({]")


# [L1] Whether A Member Has The Shape Of An Accessor: A Single Value Expression, Written Nowhere
def has_accessor_shape(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if not has_only_receiver_parameters(block, entry.node):
        return False
    if has_mutable_receiver(block, entry.node) or not _returns_value(block, entry):
        return False
    value = _single_value(block, entry)
    return value is not None and _is_read_only(block, value)


# [L2] Whether A Function Hands A Value Back: Computed Property Or Declared Non-Void Type
def _returns_value(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if is_computed_property(block, entry):
        return True
    declared = declared_return_type(entry.node)
    if declared is not None:
        return declared not in NO_VALUE_RETURN_TYPES
    return block.spec.name not in IMPLICIT_VALUE_LANGUAGES


# [L2] The One Value Expression Of The Body, Or None When It Is Anything Else
def _single_value(block: ParsedBlock, entry: FunctionEntry) -> TreeSitterNode | None:
    body = entry.node.child_by_field_name("body")
    if body is not None and body.type not in STATEMENT_CONTAINERS:
        return body
    statements = _statements(entry, body)
    if len(statements) != 1:
        return None
    statement = statements[0]
    if statement.type == "expression_statement" and block.spec.name == "rust":
        inner = statement.named_children
        statement = (
            inner[0] if len(inner) == 1 and inner[0].type == "return_expression" else statement
        )
    if statement.children and statement.children[0].text == b"return":
        values = [kid for kid in statement.named_children if kid.type not in IGNORED_BODY_NODES]
        return values[0] if values else None
    if block.spec.name in IMPLICIT_VALUE_LANGUAGES and statement.type not in NON_VALUE_STATEMENTS:
        return statement
    return None


# [L3] The Statements Of A Body: A Swift Getter Alone, Wrappers Unwrapped, Comments Dropped
def _statements(entry: FunctionEntry, body: TreeSitterNode | None) -> list[TreeSitterNode]:
    node = body if body is not None else entry.node
    for kid in entry.node.named_children if body is None else ():
        if kid.type == "computed_getter":
            node = kid
    kids = [kid for kid in node.named_children if kid.type not in IGNORED_BODY_NODES]
    docstring = kids[0].named_children if kids and kids[0].type == "expression_statement" else []
    if len(docstring) == 1 and docstring[0].type == "string":
        kids = kids[1:]
    while len(kids) == 1 and kids[0].type == "statements":
        kids = [kid for kid in kids[0].named_children if kid.type not in IGNORED_BODY_NODES]
    return kids


# [L2] Whether An Expression Assigns Nothing And Calls No Mutating Method
def _is_read_only(block: ParsedBlock, expression: TreeSitterNode) -> bool:
    text = block.source_bytes[expression.start_byte : expression.end_byte].decode(
        "utf-8", "replace"
    )
    if MUTATOR_CALL.search(text):
        return False
    stack = [expression]
    while stack:
        current = stack.pop()
        if "assign" in current.type or current.type == "update_expression":
            return False
        if current.type == "prefix_expression" and current.children[0].text == b"&":
            return False  # Swift `&x`: an inout argument is a write
        stack.extend(current.children)
    return True
