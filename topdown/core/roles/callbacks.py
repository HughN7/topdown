"""Role CALLBACK_REFERENCE: a function whose name is handed over as a value, not only called.

Evidence is a registration: the name is an argument of a call, an entry of an array, tuple, list, set, dict,
struct or initializer literal (at any depth), a parameter or typed field default, a keyed field of such a literal, or the right side of an assignment to a member
(`dev.ops = fn`). The place that receives it fixes the function's signature (a callback type, a
dispatch table, a C ABI), so the author cannot change that signature freely. A function so
referenced is an IMPOSED_SIGNATURE (see `imposed_signatures.imposition_of`).

Not evidence: a bare `_keep = fn` assignment or declaration (one throwaway line would game it), a
member read `obj.fn` of a foreign object (a self receiver `this.fn` and a path `Self::fn` count),
and a name the enclosing function rebinds as a parameter or local (it is not the function there).

Evidence is same-file only: a registry defined in another file is not seen, the same known gap as a
supertype declared elsewhere. Grammar node names are data in VALUE_LAYOUTS; the walk and name
resolution are shared.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field

from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.ts_node import TreeSitterNode

NAME_NODES = frozenset({"identifier", "shorthand_property_identifier", "simple_identifier"})
SELF_RECEIVERS = frozenset({"this", "self", "Self"})


@dataclass(frozen=True)
class ValueLayout:
    """Where one grammar holds value positions, and how a value position spells a function name.

    item_containers: every named child is a value position (argument lists, literal bodies).
    slot_fields: node type -> field whose child is a value position (pair value, keyed field).
    member_assignments: node type -> (target field, value field) of an assignment; the value counts
        only when the target is a member (`dev.ops = fn`), never for a bare `name = fn`.
    typed_assignments: node type -> (type field, value field) of an assignment; the value counts
        only when a type annotation is present (`active: Callable = fn`, a typed field default).
    wrappers: transparent nodes whose named children are the value (Go `expression_list`).
    member_fields: node type -> field naming the member in `obj.name`; counts for a self receiver.
    path_fields: node type -> field naming the last segment of a path (`Self::name`); always counts.
    operand_fields: node type -> operand field of a reference wrapper (`&name`).
    local_binders: node type -> field holding the names a declaration or assignment binds locally.
    """

    item_containers: frozenset[str] = frozenset()
    slot_fields: dict[str, str] = field(default_factory=dict)
    member_assignments: dict[str, tuple[str, str]] = field(default_factory=dict)
    typed_assignments: dict[str, tuple[str, str]] = field(default_factory=dict)
    wrappers: frozenset[str] = frozenset()
    member_fields: dict[str, str] = field(default_factory=dict)
    path_fields: dict[str, str] = field(default_factory=dict)
    operand_fields: dict[str, str] = field(default_factory=dict)
    local_binders: dict[str, str] = field(default_factory=dict)


_TS_LAYOUT = ValueLayout(
    item_containers=frozenset({"arguments", "array", "object"}),
    slot_fields={"pair": "value"},
    member_assignments={"assignment_expression": ("left", "right")},
    member_fields={"member_expression": "property"},
    local_binders={"variable_declarator": "name", "assignment_expression": "left"},
)

# Per-grammar value-position data (grammar node names only; the logic below is language-neutral).
VALUE_LAYOUTS: dict[str, ValueLayout] = {
    "python": ValueLayout(
        item_containers=frozenset({"argument_list", "tuple", "list", "set", "dictionary"}),
        slot_fields={
            "pair": "value",
            "keyword_argument": "value",
            "default_parameter": "value",
            "typed_default_parameter": "value",
        },
        member_assignments={"assignment": ("left", "right")},
        typed_assignments={"assignment": ("type", "right")},
        member_fields={"attribute": "attribute"},
        local_binders={"assignment": "left", "for_statement": "left"},
    ),
    "typescript": _TS_LAYOUT,
    "tsx": _TS_LAYOUT,
    "javascript": _TS_LAYOUT,
    "go": ValueLayout(
        item_containers=frozenset({"argument_list", "literal_value"}),
        slot_fields={"keyed_element": "value"},
        member_assignments={"assignment_statement": ("left", "right")},
        wrappers=frozenset({"expression_list", "literal_element"}),
        member_fields={"selector_expression": "field"},
        local_binders={
            "short_var_declaration": "left",
            "var_spec": "name",
            "assignment_statement": "left",
        },
    ),
    "rust": ValueLayout(
        item_containers=frozenset({"arguments", "array_expression", "tuple_expression"}),
        slot_fields={"field_initializer": "value"},
        member_assignments={"assignment_expression": ("left", "right")},
        member_fields={"field_expression": "field"},
        path_fields={"scoped_identifier": "name"},
        operand_fields={"reference_expression": "value"},
        local_binders={"let_declaration": "pattern", "for_expression": "pattern"},
    ),
    "c": ValueLayout(
        item_containers=frozenset({"argument_list", "initializer_list"}),
        slot_fields={"initializer_pair": "value"},
        member_assignments={"assignment_expression": ("left", "right")},
        member_fields={"field_expression": "field"},
        operand_fields={"pointer_expression": "argument"},
        local_binders={"init_declarator": "declarator"},
    ),
    "zig": ValueLayout(
        item_containers=frozenset({"arguments", "initializer_list"}),
        member_assignments={"assignment_expression": ("left", "right")},
        member_fields={"field_expression": "member"},
        operand_fields={"unary_expression": "argument"},
    ),
    "swift": ValueLayout(
        item_containers=frozenset({"value_argument", "array_literal", "dictionary_literal"}),
        local_binders={"pattern": "bound_identifier"},
    ),
}


# [L0] Whether A Function's Own Name Is Handed Over As A Value Somewhere In Its File
def is_callback_reference(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    name = extract_node_name(fn_node, block.source_bytes)
    names = _referenced_names(
        block.root_node, block.source_bytes, block.spec.name, block.spec.function_nodes
    )
    return name is not None and name in names


@dataclass
class _FileScope:
    """One file's walk state: its grammar layout, source, function node types, rebound names."""

    layout: ValueLayout
    source_bytes: bytes
    function_types: frozenset[str]
    rebound: dict[tuple[int, int, str], frozenset[str]] = field(default_factory=dict)


# One file's reference set is built once: the arity and escape rules ask for each function in turn.
# Holding the last root node keeps only that tree alive; a new file parses to a new root.
@functools.lru_cache(maxsize=1)
# [L1] Names Used As Values (Call Argument, Literal Entry, Keyed Field, Member Assignment) That No
# Enclosing Function Rebinds
def _referenced_names(
    root_node: TreeSitterNode,
    source_bytes: bytes,
    language: str,
    function_types: frozenset[str],
) -> frozenset[str]:
    layout = VALUE_LAYOUTS.get(language)
    if layout is None:
        return frozenset()
    scope = _FileScope(layout, source_bytes, function_types)
    names: set[str] = set()
    pending = [root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        for value in _value_positions_of(node, layout):
            spelled = _names_in_value(value, scope)
            names.update(name for name in spelled if not _is_rebound(value, name, scope))
    return frozenset(names)


# [L2] Names A Value Position Spells: A Bare Name, A Path Tail, A Self Member, Through Wrappers
def _names_in_value(value: TreeSitterNode, scope: _FileScope) -> list[str]:
    names: list[str] = []
    pending = [value]
    while pending:
        spelled, more = _spell(pending.pop(), scope.layout, scope.source_bytes)
        names.extend(spelled)
        pending.extend(more)
    return names


# [L2] Whether An Enclosing Function Rebinds The Name As A Parameter Or Local (Not The Function)
def _is_rebound(node: TreeSitterNode, name: str, scope: _FileScope) -> bool:
    current = node.parent
    while current is not None:
        if current.type in scope.function_types and name in _rebound_names(current, scope):
            return True
        current = current.parent
    return False


# [L3] Value-Position Children Of One Node: Container Items, A Keyed Field, A Member Assignment
def _value_positions_of(node: TreeSitterNode, layout: ValueLayout) -> list[TreeSitterNode]:
    if node.type in layout.item_containers:
        return list(node.named_children)
    slot_field = layout.slot_fields.get(node.type)
    if slot_field is not None:
        slot = node.child_by_field_name(slot_field)
        return [] if slot is None else [slot]
    typed = layout.typed_assignments.get(node.type)
    if typed is not None and node.child_by_field_name(typed[0]) is not None:
        slot = node.child_by_field_name(typed[1])
        return [] if slot is None else [slot]
    assignment = layout.member_assignments.get(node.type)
    if assignment is None:
        return []
    target = node.child_by_field_name(assignment[0])
    slot = node.child_by_field_name(assignment[1])
    if target is None or slot is None:
        return []
    targets = [target, *target.named_children] if target.type in layout.wrappers else [target]
    return [slot] if any(kid.type in layout.member_fields for kid in targets) else []


# [L3] The Names One Value Node Spells, And The Nodes To Look Into Next (Wrappers, `&` Operands)
def _spell(
    current: TreeSitterNode, layout: ValueLayout, source_bytes: bytes
) -> tuple[list[str], list[TreeSitterNode]]:
    if current.type in NAME_NODES:
        return [node_text(source_bytes, current)], []
    if current.type in layout.wrappers:
        return [], list(current.named_children)
    operand_field = layout.operand_fields.get(current.type)
    if operand_field is not None:
        operand = current.child_by_field_name(operand_field)
        return [], [] if operand is None else [operand]
    member_field = layout.path_fields.get(current.type)
    receiver = next(iter(current.named_children), None)
    on_self = receiver is not None and node_text(source_bytes, receiver) in SELF_RECEIVERS
    if member_field is None and on_self:
        member_field = layout.member_fields.get(current.type)
    member = None if member_field is None else current.child_by_field_name(member_field)
    return ([] if member is None else [node_text(source_bytes, member)]), []


# [L3] Names One Function Binds: Its Parameters, And The Locals Its Own Body Declares
def _rebound_names(fn_node: TreeSitterNode, scope: _FileScope) -> frozenset[str]:
    key = (fn_node.start_byte, fn_node.end_byte, fn_node.type)
    known = scope.rebound.get(key)
    if known is not None:
        return known
    names: set[str] = set()
    pending = [(param, True) for param in parameter_nodes(fn_node)]
    pending.extend((kid, False) for kid in fn_node.named_children)
    while pending:
        node, binding = pending.pop()
        if binding and node.type in NAME_NODES:
            names.add(node_text(scope.source_bytes, node))
        binder_field = scope.layout.local_binders.get(node.type)
        binder = None if binding or binder_field is None else node.child_by_field_name(binder_field)
        if binder is not None:
            pending.append((binder, True))
        slot_field = scope.layout.slot_fields.get(node.type)
        slot = None if slot_field is None else node.child_by_field_name(slot_field)
        # A parameter default binds its name, not its value (`callback=handler` does not rebind it).
        pending.extend((kid, binding) for kid in node.named_children if not binding or kid != slot)
    scope.rebound[key] = frozenset(names)
    return scope.rebound[key]
