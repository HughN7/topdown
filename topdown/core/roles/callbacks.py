"""Role CALLBACK_REFERENCE: a function whose name is used as a value in its file, not only called.

A name passed as an argument, stored in a table, array, struct or initializer field, or assigned is
a value. The place that receives it fixes the function's signature (a callback type, a dispatch
table, a C ABI), so the author cannot change that signature freely. A function so referenced is an
IMPOSED_SIGNATURE (see `imposed_signatures.is_imposed_signature`).

Evidence is same-file only: a registry defined in another file is not seen, the same known gap as a
supertype declared elsewhere. Matching is by bare name, so any value use of that name in the file
counts. Grammar node names are data in VALUE_LAYOUTS; the walk and name resolution are shared.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field

from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.ts_node import TreeSitterNode

NAME_NODES = frozenset({"identifier", "shorthand_property_identifier"})


@dataclass(frozen=True)
class ValueLayout:
    """Where one grammar holds value positions, and how a value position spells a function name.

    item_containers: every named child is a value position (argument lists, literal bodies).
    slot_fields: node type -> field whose child is a value position (assignment, pair value).
    wrappers: transparent nodes whose named children are the value (Go `expression_list`).
    member_fields: node type -> field naming the member in `obj.name` or `pkg::name`.
    operand_fields: node type -> operand field of a reference wrapper (`&name`).
    """

    item_containers: frozenset[str] = frozenset()
    slot_fields: dict[str, str] = field(default_factory=dict)
    wrappers: frozenset[str] = frozenset()
    member_fields: dict[str, str] = field(default_factory=dict)
    operand_fields: dict[str, str] = field(default_factory=dict)


_TS_LAYOUT = ValueLayout(
    item_containers=frozenset({"arguments", "array", "object"}),
    slot_fields={"pair": "value", "variable_declarator": "value", "assignment_expression": "right"},
    member_fields={"member_expression": "property"},
)

# Per-grammar value-position data (grammar node names only; the logic below is language-neutral).
VALUE_LAYOUTS: dict[str, ValueLayout] = {
    "python": ValueLayout(
        item_containers=frozenset({"argument_list"}),
        slot_fields={"pair": "value", "keyword_argument": "value", "assignment": "right"},
        member_fields={"attribute": "attribute"},
    ),
    "typescript": _TS_LAYOUT,
    "tsx": _TS_LAYOUT,
    "javascript": _TS_LAYOUT,
    "go": ValueLayout(
        item_containers=frozenset({"argument_list", "literal_value"}),
        slot_fields={
            "assignment_statement": "right",
            "short_var_declaration": "right",
            "var_spec": "value",
            "keyed_element": "value",
        },
        wrappers=frozenset({"expression_list", "literal_element"}),
        member_fields={"selector_expression": "field"},
    ),
    "rust": ValueLayout(
        item_containers=frozenset({"arguments", "array_expression", "tuple_expression"}),
        slot_fields={
            "field_initializer": "value",
            "let_declaration": "value",
            "assignment_expression": "right",
        },
        member_fields={"field_expression": "field", "scoped_identifier": "name"},
        operand_fields={"reference_expression": "value"},
    ),
    "c": ValueLayout(
        item_containers=frozenset({"argument_list", "initializer_list"}),
        slot_fields={
            "initializer_pair": "value",
            "init_declarator": "value",
            "assignment_expression": "right",
        },
        member_fields={"field_expression": "field"},
        operand_fields={"pointer_expression": "argument"},
    ),
    "zig": ValueLayout(
        item_containers=frozenset({"arguments", "initializer_list"}),
        slot_fields={"assignment_expression": "right"},
        member_fields={"field_expression": "member"},
        operand_fields={"unary_expression": "argument"},
    ),
}


# [L0] Whether A Function's Own Name Is Used As A Value Somewhere In Its File
def is_callback_reference(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    name = extract_node_name(fn_node, block.source_bytes)
    return name is not None and name in _referenced_names(
        block.root_node, block.source_bytes, block.spec.name
    )


# One file's reference set is built once: the arity and escape rules ask for each function in turn.
# Holding the last root node keeps only that tree alive; a new file parses to a new root.
@functools.lru_cache(maxsize=1)
# [L1] Bare Names The File Uses As Values (Argument, Table Entry, Field Initializer, Assignment)
def _referenced_names(
    root_node: TreeSitterNode, source_bytes: bytes, language: str
) -> frozenset[str]:
    layout = VALUE_LAYOUTS.get(language)
    if layout is None:
        return frozenset()
    names: set[str] = set()
    pending = [root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        for candidate in _value_positions_of(node, layout):
            names.update(_names_in_value(candidate, layout, source_bytes))
    return frozenset(names)


# [L2] Value-Position Children Of One Node: Every Item Of A Container, Or One Slot Field
def _value_positions_of(node: TreeSitterNode, layout: ValueLayout) -> list[TreeSitterNode]:
    if node.type in layout.item_containers:
        return list(node.named_children)
    if node.type in layout.slot_fields:
        slot = node.child_by_field_name(layout.slot_fields[node.type])
        return [] if slot is None else [slot]
    return []


# [L2] Names A Value Position Spells: A Bare Name, A Member Name, Or Through Wrappers And `&`
def _names_in_value(value: TreeSitterNode, layout: ValueLayout, source_bytes: bytes) -> list[str]:
    names: list[str] = []
    pending = [value]
    while pending:
        current = pending.pop()
        if current.type in NAME_NODES:
            names.append(node_text(source_bytes, current))
        elif current.type in layout.member_fields:
            members = _field_child(current, layout.member_fields[current.type])
            names.extend(node_text(source_bytes, member) for member in members)
        elif current.type in layout.operand_fields:
            pending.extend(_field_child(current, layout.operand_fields[current.type]))
        elif current.type in layout.wrappers:
            pending.extend(current.named_children)
    return names


# [L3] The Child In One Field As A List: Empty When The Grammar Left The Field Out
def _field_child(node: TreeSitterNode, field_name: str) -> list[TreeSitterNode]:
    child = node.child_by_field_name(field_name)
    return [] if child is None else [child]
