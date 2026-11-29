"""R4 property-read exemption: reading a Swift computed property, or calling a tiny zero-argument
accessor (Swift and Rust), creates no order edge. Normal Swift layout (a computed property above its
user) is therefore not an order violation. is_accessor is language-neutral; R8 reuses it.
"""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.roles.members import (
    PROPERTY_READ_LANGUAGES,
    has_only_receiver_parameters,
    is_computed_property,
    is_ui_element_member,
)
from topdown.core.rules.canon01_size import body_code_lines

# Role ACCESSOR_MAX_CODE_LINES: the longest body (in body_code_lines) an accessor may have.
ACCESSOR_MAX_CODE_LINES = 3


# [L1] Keys Of Members Exempt From Tier Tags: UI Elements, Accessors, Requirement Members
def tier_exempt_keys(
    block: ParsedBlock, members: Sequence[FunctionEntry], edges: CallGraph
) -> frozenset[FnKey]:
    called: set[FnKey] = set().union(*edges.values())
    exempt: set[FnKey] = set()
    for entry in members:
        if (
            is_ui_element_member(block, entry)
            or is_accessor(block, entry)
            or _is_requirement_member(block, entry, called)
        ):
            exempt.add((entry.name, entry.start_line))
    return frozenset(exempt)


# [L1] Whether A Member's Reads Create No Order Edge: A Swift Computed Property Or A Tiny Accessor
def is_property_read_exempt(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if block.spec.name not in PROPERTY_READ_LANGUAGES:
        return False
    return is_computed_property(block, entry) or is_accessor(block, entry)


# [L2] Whether A Function Is An Accessor: Receiver-Only Parameters And At Most Three Code Lines
def is_accessor(block: ParsedBlock, entry: FunctionEntry) -> bool:
    return (
        has_only_receiver_parameters(block, entry.node)
        and body_code_lines(block, entry) <= ACCESSOR_MAX_CODE_LINES
    )


# [L2] Whether A Member Is Entered From Outside Its Type: Imposed, Or Unresolved And Never Called
def _is_requirement_member(block: ParsedBlock, entry: FunctionEntry, called: set[FnKey]) -> bool:
    imposition = imposition_of(block, entry.node)
    if imposition is Imposition.IMPOSED:
        return True
    return imposition is Imposition.UNRESOLVED and (entry.name, entry.start_line) not in called
