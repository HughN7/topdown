"""Source spans a test registration owns outside its callback body: its scaffolding tokens.

A token is scaffolding only when it can hide no code: the registered callee (`it`, `it.skip`,
`it.each(rows)`), brackets and commas of the call, `async`/`function`/`=>`, plain callback
parameters, a single-line literal title and a numeric timeout. Any other token (a computed title,
an options object, a default value, a type annotation, a table) is not owned, so the line it sits
on stays counted in the enclosing unit. Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Iterator

from topdown.core.ir.registration_units import RegistrationUnit
from topdown.core.ts_node import TreeSitterNode

Span = tuple[tuple[int, int], tuple[int, int]]
CALL_TOKENS = frozenset({"(", ")", ",", "number", "comment"})
CALLBACK_TOKENS = frozenset({"async", "function", "=>", "identifier", "comment"})
PARAMETER_TOKENS = frozenset(
    {"identifier", "(", ")", ",", "{", "}", "shorthand_property_identifier_pattern"}
)
LITERAL_TITLES = frozenset({"string", "template_string"})


# [L0] Owned Spans Of One Registration: Its Scaffolding Tokens Plus Its Callback Body (Row/Column)
def owned_spans(unit: RegistrationUnit) -> list[Span]:
    spans: list[Span] = []
    callee = unit.call.child_by_field_name("function")
    if callee is not None and _plain_callee(callee):
        spans.extend(_leaf_spans(callee))
    arguments = unit.call.child_by_field_name("arguments")
    for child in arguments.children if arguments is not None else ():
        spans.extend(_argument_spans(child, unit))
    spans.extend(_callback_spans(unit.node))
    body = unit.node.child_by_field_name("body")
    if body is not None:
        spans.append((body.start_point, body.end_point))
    return spans


# [L1] Owned Spans Of One Argument: Call Punctuation, A Literal Title Or A Number (Not The Callback)
def _argument_spans(child: TreeSitterNode, unit: RegistrationUnit) -> list[Span]:
    if child.type in CALL_TOKENS:
        return _leaf_spans(child)
    if _same(child, unit.node):
        return []
    is_title = unit.title_node is not None and _same(child, unit.title_node)
    return _leaf_spans(child) if is_title and _plain_title(child) else []


# [L1] Callback Tokens Outside The Body: `async`, `function`, a name, `=>` and plain parameters
def _callback_spans(callback: TreeSitterNode) -> list[Span]:
    body = callback.child_by_field_name("body")
    spans: list[Span] = []
    for child in callback.children:
        if body is not None and _same(child, body):
            continue
        if child.type in CALLBACK_TOKENS:
            spans.extend(_leaf_spans(child))
        elif child.type == "formal_parameters":
            spans.extend(_leaf_spans(child, PARAMETER_TOKENS))
    return spans


# [L2] True When A Callee Is A Chain Of Names And Calls Whose Arguments Are Single Names
def _plain_callee(node: TreeSitterNode | None) -> bool:
    while node is not None:
        if node.type == "identifier":
            return True
        if node.type == "member_expression":
            node = node.child_by_field_name("object")
            continue
        if node.type != "call_expression" or not _plain_arguments(node):
            return False
        node = node.child_by_field_name("function")
    return False


# [L2] Token Spans Of A Node As Row/Column Pairs; None Of Them When A Token Is Outside `allowed`
def _leaf_spans(node: TreeSitterNode, allowed: frozenset[str] | None = None) -> list[Span]:
    leaves = list(_leaves(node))
    if allowed is not None and any(leaf.type not in allowed for leaf in leaves):
        return []
    return [(leaf.start_point, leaf.end_point) for leaf in leaves]


# [L3] True When A Call's Arguments Are At Most One Name Or Dotted Chain Of Names
def _plain_arguments(call: TreeSitterNode) -> bool:
    arguments = call.child_by_field_name("arguments")
    if arguments is None or arguments.type != "arguments":
        return False
    names = [kid for kid in arguments.named_children if kid.type != "comment"]
    if len(names) > 1:
        return False
    for node in names:
        while node is not None and node.type == "member_expression":
            node = node.child_by_field_name("object")
        if node is None or node.type != "identifier":
            return False
    return True


# [L3] True When A Title Is A Single-Line String Or Substitution-Free Template, Or A Name
def _plain_title(node: TreeSitterNode) -> bool:
    if node.type not in LITERAL_TITLES:
        return node.type == "identifier"
    if node.start_point[0] != node.end_point[0]:
        return False
    return all(kid.type != "template_substitution" for kid in node.named_children)


# [L3] Tokens (Childless Nodes) Under A Node In Source Order
def _leaves(node: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack = [node]
    while stack:
        current = stack.pop()
        if not current.children:
            yield current
            continue
        stack.extend(reversed(current.children))


# [L3] True When Two Nodes Cover The Same Bytes
def _same(first: TreeSitterNode, second: TreeSitterNode) -> bool:
    return first.start_byte == second.start_byte and first.end_byte == second.end_byte
