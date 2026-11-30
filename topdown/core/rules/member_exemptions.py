"""R4 property-read exemption: reading a Swift computed property, or calling a tiny zero-argument
accessor (Swift and Rust), creates no order edge. Normal Swift layout (a computed property above its
user) is therefore not an order violation. is_accessor is language-neutral; R8 reuses it.

An accessor returns a value, changes no field of its receiver, and calls only other accessors of
its type. accessor_keys works that out over one type's call edges, so a short method that changes
self and calls on is not taken for a getter.
"""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.roles.members import (
    NO_VALUE_RETURN_TYPES,
    PROPERTY_READ_LANGUAGES,
    declared_return_type,
    has_mutable_receiver,
    has_only_receiver_parameters,
    has_value_return,
    is_computed_property,
    is_ui_element_member,
    writes_receiver,
)
from topdown.core.rules.canon01_size import body_code_lines

# Role ACCESSOR_MAX_CODE_LINES: the longest body (in body_code_lines) an accessor may have.
ACCESSOR_MAX_CODE_LINES = 3


# [L0] Keys Of Members Exempt From Tier Tags: UI Elements, Accessors, Requirement Members
def tier_exempt_keys(
    block: ParsedBlock, members: Sequence[FunctionEntry], edges: CallGraph
) -> frozenset[FnKey]:
    called: set[FnKey] = set().union(*edges.values())
    accessors = accessor_keys(block, members, edges)
    exempt: set[FnKey] = set()
    for entry in members:
        key = (entry.name, entry.start_line)
        if (
            is_ui_element_member(block, entry)
            or key in accessors
            or _is_requirement_member(block, entry, called)
        ):
            exempt.add(key)
    return frozenset(exempt)


# [L0] Keys Of Members Whose Reads Create No Order Edge: Swift Computed Properties And Accessors
def property_read_keys(
    block: ParsedBlock, members: Sequence[FunctionEntry], edges: CallGraph
) -> frozenset[FnKey]:
    if block.spec.name not in PROPERTY_READ_LANGUAGES:
        return frozenset()
    accessors = accessor_keys(block, members, edges)
    return frozenset(
        (entry.name, entry.start_line)
        for entry in members
        if is_computed_property(block, entry) or (entry.name, entry.start_line) in accessors
    )


# [L1] Keys Of The Accessors Of One Type: Accessor Shape, And Calls Only To Other Accessors
def accessor_keys(
    block: ParsedBlock, members: Sequence[FunctionEntry], edges: CallGraph
) -> frozenset[FnKey]:
    shaped = {(entry.name, entry.start_line) for entry in members if is_accessor(block, entry)}
    return _least_callers_closed(shaped, edges)


# [L2] The Least Set Of Shaped Keys Whose Every Callee Is Already In The Set (A Cycle Stays Out)
def _least_callers_closed(shaped: set[FnKey], edges: CallGraph) -> frozenset[FnKey]:
    accessors: frozenset[FnKey] = frozenset()
    while True:
        grown = frozenset(
            key for key in shaped if key not in accessors and edges.get(key, set()) <= accessors
        )
        if not grown:
            return accessors
        accessors |= grown


# [L2] Whether A Function Is An Accessor: Receiver-Only Parameters, Short Body, Value, No Writes
def is_accessor(block: ParsedBlock, entry: FunctionEntry) -> bool:
    return (
        has_only_receiver_parameters(block, entry.node)
        and body_code_lines(block, entry) <= ACCESSOR_MAX_CODE_LINES
        and _returns_value(block, entry)
        and not has_mutable_receiver(block, entry.node)
        and not writes_receiver(block, entry.node)
    )


# [L3] Whether A Function Returns A Value: Computed Property, Non-Void Declared Type, Or A Return
def _returns_value(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if is_computed_property(block, entry):
        return True
    declared = declared_return_type(entry.node)
    if declared is not None:
        return declared not in NO_VALUE_RETURN_TYPES
    return has_value_return(block, entry.node)


# [L2] Whether A Member Is Entered From Outside Its Type: Imposed, Or Unresolved And Never Called
def _is_requirement_member(block: ParsedBlock, entry: FunctionEntry, called: set[FnKey]) -> bool:
    imposition = imposition_of(block, entry.node)
    if imposition is Imposition.IMPOSED:
        return True
    return imposition is Imposition.UNRESOLVED and (entry.name, entry.start_line) not in called
