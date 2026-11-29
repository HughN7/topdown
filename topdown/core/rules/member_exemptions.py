"""R4 property-read exemption: reading a Swift computed property, or calling a tiny zero-argument
accessor (Swift and Rust), creates no order edge. Normal Swift layout (a computed property above its
user) is therefore not an order violation. is_accessor is language-neutral; R8 reuses it.
"""

from __future__ import annotations

from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.members import (
    PROPERTY_READ_LANGUAGES,
    has_only_receiver_parameters,
    is_computed_property,
)
from topdown.core.rules.canon01_size import body_code_lines

# Role ACCESSOR_MAX_CODE_LINES: the longest body (in body_code_lines) an accessor may have.
ACCESSOR_MAX_CODE_LINES = 3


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
