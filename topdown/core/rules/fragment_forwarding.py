"""Structural test for a forwarding body: one call whose arguments are exactly the parameters.

A trampoline must forward to a project function. That test is structural rather than a list of
builtin names: a callee is a project function when it is a bare name defined in the same file or
bound by an import that reaches project code, or when it is called through the receiver of the
enclosing method (`self`, `this`). Every other callee is not: a builtin (`dict`, `Number`), a stdlib
name, or a method on another receiver (`PATTERN.test`, `self.store.get`). A name list cannot cover
stdlib imports or C libc, and a missing entry would flag a non-forwarder; the structural rule
treats an unknown name as not a project function, so the rule errs toward silence. Stdlib module
roots and receiver names are per-language role data in roles/fragments.py.
"""

from __future__ import annotations

from topdown.core.ir.symbols import IDENT_NODE_TYPES
from topdown.core.ir.unit_names import SELF_PARAMETERS
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.fragments import (
    ARGUMENT_CARRIERS,
    ARGUMENT_NODES,
    BODY_SEQUENCES,
    FORWARD_WRAPPERS,
    PARAMETER_CONTAINERS,
    PARAMETER_FIELD_CHAIN,
    PARAMETER_NAME_FIELDS,
    PARAMETER_NODES,
    RECEIVER_NAMES,
)
from topdown.core.rules.fragment_tree import (
    all_functions,
    callee_node,
    callee_receiver,
    container_of,
    project_import_names,
    significant,
    text_of,
)
from topdown.core.ts_node import TreeSitterNode


# [L1] The Single Forwarding Call A Body Reduces To, Or None
def forwarded_call(block: ParsedBlock, entry: FunctionEntry) -> TreeSitterNode | None:
    body = entry.node.child_by_field_name("body")
    if body is None:
        return None
    statements = _statements(block, body)
    if len(statements) != 1:
        return None
    return _unwrap_call(block, statements[0])


# [L0] The Call's Argument Names Equal The Function's Own Parameter Names, Each Used Exactly Once
def forwards_exactly_parameters(
    block: ParsedBlock, entry: FunctionEntry, call: TreeSitterNode
) -> bool:
    params = _parameter_names(block, entry)
    args = _argument_names(block, call)
    if not params or args is None:
        return False
    return sorted(params) == sorted(args)


# [L0] A Project Callee: Same-File Function, Name From A Non-Stdlib Import, Or The Receiver's Method
def is_project_callee(block: ParsedBlock, call: TreeSitterNode) -> bool:
    receiver = callee_receiver(block, call)
    if receiver is not None:
        return receiver in RECEIVER_NAMES[block.spec.name]
    name = text_of(block, callee_node(call))
    same_file = {entry.name for entry in all_functions(block)}
    return name in same_file or name in project_import_names(block)


# [L2] The Significant Statements Of A Body, Looking Through Single Sequence Wrappers (Go, Swift)
def _statements(block: ParsedBlock, body: TreeSitterNode) -> list[TreeSitterNode]:
    nodes = significant(block, body)
    sequences = BODY_SEQUENCES[block.spec.name]
    while len(nodes) == 1 and nodes[0].type in sequences:
        nodes = significant(block, nodes[0])
    return nodes


# [L2] Look Through Statement Wrappers To The Call They Hold; None When The Node Is Not A Call
def _unwrap_call(block: ParsedBlock, node: TreeSitterNode) -> TreeSitterNode | None:
    wrappers = FORWARD_WRAPPERS[block.spec.name]
    current = node
    while current.type in wrappers:
        inner = significant(block, current)
        if len(inner) != 1:
            return None
        current = inner[0]
    return current if current.type in block.spec.call_nodes else None


# [L1] Plain Argument Names Of A Call, Or None When An Argument Is Not A Bare Name Or Keyword Pair
def _argument_names(block: ParsedBlock, call: TreeSitterNode) -> list[str] | None:
    names: list[str] = []
    for argument in _argument_nodes(block, call):
        value = argument.child_by_field_name("value")
        target = argument if value is None else value
        if target.type not in IDENT_NODE_TYPES:
            return None
        name = text_of(block, target)
        keyword = argument.child_by_field_name("name")
        if keyword is not None and text_of(block, keyword) != name:
            return None
        names.append(name)
    return names


# [L1] Bound Names Of The Function's Parameters, Excluding The Receiver (self, cls)
def _parameter_names(block: ParsedBlock, entry: FunctionEntry) -> list[str]:
    names: list[str] = []
    for holder in _parameter_holders(block, entry):
        name_node = _parameter_name_node(holder)
        if name_node is None:
            return []
        name = text_of(block, name_node)
        if name not in SELF_PARAMETERS:
            names.append(name)
    return names


# [L2] Argument Nodes Of A Call: The `arguments` Field, Or Swift's Carried value_argument Nodes
def _argument_nodes(block: ParsedBlock, call: TreeSitterNode) -> list[TreeSitterNode]:
    container = call.child_by_field_name("arguments")
    if container is not None:
        return significant(block, container)
    return _carried_arguments(block, call)


# [L2] Parameter Nodes: The Container Reached By The Field Chain, Or Unlabeled Children (Swift, Zig)
def _parameter_holders(block: ParsedBlock, entry: FunctionEntry) -> list[TreeSitterNode]:
    chain = PARAMETER_FIELD_CHAIN[block.spec.name]
    if not chain:
        return _unlabeled_holders(block, entry)
    container = container_of(entry.node, chain)
    return [] if container is None else significant(block, container)


# [L3] The Identifier Binding A Parameter: The Holder, A Name Field, Or Its First Identifier
def _parameter_name_node(holder: TreeSitterNode) -> TreeSitterNode | None:
    if holder.type in IDENT_NODE_TYPES:
        return holder
    for field in PARAMETER_NAME_FIELDS:
        named = holder.child_by_field_name(field)
        if named is not None and named.type in IDENT_NODE_TYPES:
            return named
    return next((child for child in holder.named_children if child.type in IDENT_NODE_TYPES), None)


# [L3] Swift-Style Arguments: Walk The Carrier Wrappers Down To Each value_argument Node
def _carried_arguments(block: ParsedBlock, node: TreeSitterNode) -> list[TreeSitterNode]:
    carriers = ARGUMENT_CARRIERS[block.spec.name]
    arguments = ARGUMENT_NODES[block.spec.name]
    found: list[TreeSitterNode] = []
    pending = list(reversed(significant(block, node)))
    while pending:
        child = pending.pop()
        if child.type in arguments:
            found.append(child)
        elif child.type in carriers:
            pending.extend(reversed(significant(block, child)))
    return found


# [L3] Parameter Nodes Held As Direct Children, Or Inside An Unlabeled Container (Zig `parameters`)
def _unlabeled_holders(block: ParsedBlock, entry: FunctionEntry) -> list[TreeSitterNode]:
    kinds = PARAMETER_NODES[block.spec.name]
    wrappers = PARAMETER_CONTAINERS[block.spec.name]
    holders: list[TreeSitterNode] = []
    for child in significant(block, entry.node):
        if child.type in kinds:
            holders.append(child)
        elif child.type in wrappers:
            holders.extend(
                grandchild for grandchild in significant(block, child) if grandchild.type in kinds
            )
    return holders
