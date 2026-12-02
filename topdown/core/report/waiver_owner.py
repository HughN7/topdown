"""Owner-qualified symbols for the declarations a waiver can sit on (pure: no I/O)."""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.ir.unit_names import receiver_name, type_name
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.report.outline import owned_members
from topdown.core.rules.canon01_order import OWNER_TYPES


# [L0] One Symbol Per Function: Members `Outer.Inner.m`, Go Methods `Receiver.m`, Else Its Name
def waiver_owner_symbols(block: ParsedBlock, functions: Sequence[FunctionEntry]) -> list[str]:
    owners = {id(entry): owner for owner, entry in owned_members(block)}
    symbols: list[str] = []
    for entry in functions:
        owner = owners.get(id(entry))
        if owner is not None:
            symbols.append(".".join([*_outer_classes(block, entry), owner, entry.name]))
            continue
        receiver = receiver_name(entry.node, block.source_bytes)
        symbols.append(entry.name if receiver is None else f"{receiver}.{entry.name}")
    return symbols


# [L1] Classes Around The Member's Own Owner, Outermost First (Stops At An Enclosing Function)
def _outer_classes(block: ParsedBlock, entry: FunctionEntry) -> list[str]:
    names: list[str] = []
    current = entry.node.parent
    while current is not None and current.type not in block.spec.function_nodes:
        name = type_name(current, block.source_bytes)[0] if current.type in OWNER_TYPES else None
        if name is not None:
            names.append(name)
        current = current.parent
    return names[:0:-1]
