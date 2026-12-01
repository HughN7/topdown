"""Swift escape-bag exemption for erased values an Apple API itself dictates (CANON-03/escape-bag).

Keychain queries (`SecItemAdd(query as CFDictionary, nil)`), notification payloads
(`post(name:object:userInfo:)`, `Notification(name:object:userInfo:)`) and event-monitor tokens
(`NSEvent.addLocalMonitorForEvents`) are typed `Any` by the platform, not by the author. The
exemption is data flow inside one function or file, never a list of variable names: an erased
parameter passed directly to one of these calls at its known position or label, and a stored
property assigned the result of a monitor factory. A plain `[String: Any]` property, or a dictionary
built and returned, still reports.
"""

from __future__ import annotations

from collections.abc import Mapping

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import iter_nodes, text_of
from topdown.core.ts_node import TreeSitterNode

# Callee -> (zero-based positions of unlabelled arguments, argument labels) taking the erased value
APPLE_DICT_SINKS: Mapping[str, tuple[tuple[int, ...], tuple[str, ...]]] = {
    "SecItemAdd": ((0,), ()),
    "SecItemCopyMatching": ((0,), ()),
    "SecItemUpdate": ((0, 1), ()),
    "SecItemDelete": ((0,), ()),
    "post": ((), ("userInfo",)),
    "Notification": ((), ("userInfo",)),
}
MONITOR_FACTORIES = frozenset({"addLocalMonitorForEvents", "addGlobalMonitorForEvents"})


# [L1] Names Of A Function's Parameters Passed Straight To An Apple API At A Known Argument Position
def api_flowing_params(block: ParsedBlock, fn_node: TreeSitterNode) -> frozenset[str]:
    body = fn_node.child_by_field_name("body")
    if block.spec.name != "swift" or body is None:
        return frozenset()
    names: set[str] = set()
    for node in iter_nodes(body):
        sink = APPLE_DICT_SINKS.get(_callee_name(block, node))
        if sink is not None:
            names |= _sink_arguments(block, node, sink)
    return frozenset(names)


# [L1] Declared Name Of The Swift Parameter That Owns A Type Node, Else None
def param_name_of(block: ParsedBlock, type_node: TreeSitterNode) -> str | None:
    owner = type_node.parent
    while owner is not None and owner.type not in {"parameter", "function_declaration"}:
        owner = owner.parent
    if owner is None or owner.type != "parameter":
        return None
    name = owner.child_by_field_name("name")
    return None if name is None else text_of(block, name)


# [L0] Stored-Property Names Assigned The Result Of A Monitor Factory Anywhere In The File
def monitor_fields(block: ParsedBlock) -> frozenset[str]:
    if block.spec.name != "swift":
        return frozenset()
    names: set[str] = set()
    for node in iter_nodes(block.root_node):
        if node.type == "assignment":
            names |= _assigned_monitor(block, node)
        elif node.type == "property_declaration":
            names |= _initialised_monitor(block, node)
    return frozenset(names)


# [L2] The Property Name An Assignment Stores A Monitor Result Into (`m = ...`, `self.m = ...`)
def _assigned_monitor(block: ParsedBlock, node: TreeSitterNode) -> set[str]:
    kids = node.named_children
    target = next((kid for kid in kids if kid.type == "directly_assignable_expression"), None)
    if target is None or _callee_name(block, kids[-1]) not in MONITOR_FACTORIES:
        return set()
    return {text_of(block, target).removeprefix("self.")}


# [L2] The Property Name A Declaration Initialises With A Monitor Factory Result
def _initialised_monitor(block: ParsedBlock, node: TreeSitterNode) -> set[str]:
    kids = node.named_children
    pattern = next((kid for kid in kids if kid.type == "pattern"), None)
    if pattern is None or _callee_name(block, kids[-1]) not in MONITOR_FACTORIES:
        return set()
    return {text_of(block, pattern)}


# [L3] Rightmost Name Of A Call's Callee (`NotificationCenter.default.post` gives post), else ""
def _callee_name(block: ParsedBlock, node: TreeSitterNode) -> str:
    if node.type != "call_expression" or not node.named_children:
        return ""
    callee = node.named_children[0]
    if callee.type == "navigation_expression":
        suffixes = [kid for kid in callee.named_children if kid.type == "navigation_suffix"]
        callee = suffixes[-1] if suffixes else callee
    if callee.type not in {"simple_identifier", "navigation_suffix"}:
        return ""
    return text_of(block, callee).lstrip(".")


# [L2] Bare Names Passed At The Sink's Positions Or Labels (`query as CFDictionary` gives query)
def _sink_arguments(
    block: ParsedBlock, call: TreeSitterNode, sink: tuple[tuple[int, ...], tuple[str, ...]]
) -> set[str]:
    positions, labels = sink
    names: set[str] = set()
    unlabelled = 0
    for argument in _direct_arguments(call):
        label = next(
            (kid for kid in argument.named_children if kid.type == "value_argument_label"), None
        )
        if label is None:
            unlabelled += 1
        taken = (
            text_of(block, label).rstrip(":") in labels
            if label is not None
            else unlabelled - 1 in positions
        )
        name = _argument_name(block, argument)
        if name and taken:
            names.add(name)
    return names


# [L3] The `value_argument` Nodes Directly Under A Call's Parentheses (not nested calls')
def _direct_arguments(call: TreeSitterNode) -> list[TreeSitterNode]:
    suffix = next((kid for kid in call.named_children if kid.type == "call_suffix"), None)
    arguments = None
    if suffix is not None:
        arguments = next(
            (kid for kid in suffix.named_children if kid.type == "value_arguments"), None
        )
    return [] if arguments is None else list(arguments.named_children)


# [L3] The Bare Identifier An Argument Passes, Looking Through `as CFDictionary`; "" otherwise
def _argument_name(block: ParsedBlock, argument: TreeSitterNode) -> str:
    value = argument.named_children[-1] if argument.named_children else None
    if value is not None and value.type == "as_expression":
        value = value.named_children[0] if value.named_children else None
    if value is None or value.type != "simple_identifier":
        return ""
    return text_of(block, value)
