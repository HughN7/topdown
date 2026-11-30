"""Role CALLBACK_FAMILY_PARAMETER: a parameter that a family of sibling functions declares alike.

A delegate or C-callback signature repeats across handlers (`func newTab(_ app: App, target: T)`),
and each handler reads only the parameters it needs. A parameter that at least
SIGNATURE_FAMILY_MIN_SIZE functions of one container declare identically at the same position is
the family's, not the author's, so a handler that leaves it unread cannot drop it. Swift only.
"""

from __future__ import annotations

from topdown.core.ir.nodes import node_text
from topdown.core.models import ParsedBlock
from topdown.core.roles.imposed_signatures import SIGNATURE_FAMILY_MIN_SIZE, TRANSPARENT_WRAPPERS
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.ts_node import TreeSitterNode

PARAMETER_FAMILY_LANGUAGES = frozenset({"swift"})

ParameterKey = tuple[tuple[object, ...], int, str]
ParameterIndex = dict[ParameterKey, int]

# The last file's index is kept by tree identity, as imposed_signatures keeps its family index.
_PARAMETER_SLOT: list[tuple[TreeSitterNode, ParameterIndex]] = []


# [L0] Whether The Named Parameter Of A Function Is Declared Alike, At The Same Position, By At
# Least SIGNATURE_FAMILY_MIN_SIZE Functions Of Its Container (A Callback Family)
def shares_family_parameter(block: ParsedBlock, fn_node: TreeSitterNode, name: str) -> bool:
    if block.spec.name not in PARAMETER_FAMILY_LANGUAGES:
        return False
    index = _parameter_index(block)
    container = _container_of(fn_node)
    for position, param in enumerate(parameter_nodes(fn_node)):
        declared = param.child_by_field_name("name")
        if declared is not None and node_text(block.source_bytes, declared) == name:
            key = (container, position, _flat_text(block.source_bytes, param))
            return index.get(key, 0) >= SIGNATURE_FAMILY_MIN_SIZE
    return False


# [L2] (Container, Position, Parameter Text) -> How Many Functions Declare It; Built Once Per File
def _parameter_index(block: ParsedBlock) -> ParameterIndex:
    if _PARAMETER_SLOT and _PARAMETER_SLOT[0][0] is block.root_node:
        return _PARAMETER_SLOT[0][1]
    index: ParameterIndex = {}
    for entry in (*block.top_functions, *block.member_functions):
        container = _container_of(entry.node)
        for position, param in enumerate(parameter_nodes(entry.node)):
            key = (container, position, _flat_text(block.source_bytes, param))
            index[key] = index.get(key, 0) + 1
    _PARAMETER_SLOT[:] = [(block.root_node, index)]
    return index


# [L3] A Function's Container: Its Nearest Parent Outside Decorator And Export Wrappers
def _container_of(fn_node: TreeSitterNode) -> tuple[object, ...]:
    holder = fn_node.parent
    while holder is not None and holder.type in TRANSPARENT_WRAPPERS and holder.parent is not None:
        holder = holder.parent
    return () if holder is None else (holder.type, holder.start_byte, holder.end_byte)


# [L3] A Parameter's Text With All Whitespace Removed
def _flat_text(source_bytes: bytes, param: TreeSitterNode) -> str:
    return "".join(node_text(source_bytes, param).split())
