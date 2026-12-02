"""Test registrations (describe/it/hooks) as units with stable title symbols (TS/JS/Svelte only).

A registration is a call such as `it('title', () => { ... })` whose callback is a function literal,
found at any depth (inside loops, conditionals and other callbacks). Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.models import ParsedBlock
from topdown.core.ts_node import TreeSitterNode

REGISTRATION_NAMES = frozenset(
    {
        "describe",
        "suite",
        "context",
        "it",
        "test",
        "specify",
        "beforeEach",
        "afterEach",
        "beforeAll",
        "afterAll",
    }
)
REGISTRATION_MODIFIERS = frozenset(
    {"each", "skip", "only", "todo", "concurrent", "runIf", "skipIf", "for", "if", "todoIf"}
)
REGISTRATION_LANGUAGES = frozenset({"typescript", "tsx", "javascript"})
CALLBACK_NODES = frozenset(
    {"arrow_function", "function_expression", "function", "generator_function"}
)
TITLE_ROOT = "[test] "
TITLE_JOINER = " / "
ORDINAL_MARK = "~"
UNSTABLE_MARK = "#"
UNSTABLE_NOTE = " (unstable id: #{ordinal} can shift)"
ESCAPED_CHARS = "\\/~#."
MODULE_PARENT = "<module>"

CallbackKey = tuple[int, int]


class _Found(NamedTuple):
    title: str | None
    callback: TreeSitterNode
    title_node: TreeSitterNode | None
    call: TreeSitterNode


class RegistrationUnit(NamedTuple):
    symbol: str
    node: TreeSitterNode
    start_line: int
    end_line: int
    parent: int  # index of the enclosing registration unit, -1 at the top
    ordinal: int  # unstable units only: position among them under one parent (else 0)
    call: TreeSitterNode  # the whole registration call, callee and arguments included
    frame: frozenset[int]  # call, callback-opening and title lines: the call's own scaffolding


# [L0] Registration Callbacks Of One Block In File Order (Empty Outside TS/JS)
def registration_units(block: ParsedBlock) -> tuple[RegistrationUnit, ...]:
    if block.spec.name not in REGISTRATION_LANGUAGES:
        return ()
    units: list[RegistrationUnit] = []
    seen: dict[tuple[int, str | None], int] = {}
    adopted: dict[CallbackKey, int] = {}
    stack: list[tuple[TreeSitterNode, int]] = [(block.root_node, -1)]
    while stack:
        node, parent = stack.pop()
        if node.type in CALLBACK_NODES:
            parent = adopted.pop((node.start_byte, node.end_byte), parent)
        found = _registration(node) if node.type == "call_expression" else None
        if found is not None:
            units.append(_unit(units, seen, found, parent))
            adopted[(found.callback.start_byte, found.callback.end_byte)] = len(units) - 1
        stack.extend((child, parent) for child in reversed(node.named_children))
    return tuple(units)


# [L0] Symbol For A Title Under Parent Titles; `None` Title Is Unstable And Falls Back To #N
def title_symbol(parents: tuple[str, ...], title: str | None, ordinal: int) -> str:
    symbol = ""
    for parent in parents:
        symbol = _child_symbol(symbol, parent, 1)
    return _child_symbol(symbol, title, ordinal)


# [L3] Message Suffix For A Unit Whose Symbol Is Not Title-Based
def unstable_note(unit: RegistrationUnit) -> str:
    return UNSTABLE_NOTE.format(ordinal=unit.ordinal) if unit.ordinal else ""


# [L1] The Unit For One Registration: Symbol Under Its Parent, With Sibling Ordinals
def _unit(
    units: Sequence[RegistrationUnit],
    seen: dict[tuple[int, str | None], int],
    registration: _Found,
    parent: int,
) -> RegistrationUnit:
    title, callback, title_node, call = registration
    normalised = " ".join(title.split()) if title is not None else ""
    key = (parent, normalised or None)
    seen[key] = seen.get(key, 0) + 1
    parent_symbol = units[parent].symbol if parent >= 0 else ""
    symbol = _child_symbol(parent_symbol, normalised or None, seen[key])
    start, end = callback.start_point[0] + 1, callback.end_point[0] + 1
    ordinal = 0 if normalised else seen[key]
    return RegistrationUnit(
        symbol, callback, start, end, parent, ordinal, call, _frame(call, callback, title_node)
    )


# [L3] The Lines Holding A Call's Start, Its Callback's Opening, Its End And Its Title
def _frame(
    call: TreeSitterNode, callback: TreeSitterNode, title_node: TreeSitterNode | None
) -> frozenset[int]:
    lines = {call.start_point[0] + 1, call.end_point[0] + 1, callback.start_point[0] + 1}
    if title_node is not None:
        lines.update(range(title_node.start_point[0] + 1, title_node.end_point[0] + 2))
    return frozenset(lines)


# [L2] One Segment Under A Parent Symbol: Escaped Title With `~N` Among Same-Titled Siblings
def _child_symbol(parent_symbol: str, title: str | None, ordinal: int) -> str:
    if title is None:
        return f"{parent_symbol or TITLE_ROOT + MODULE_PARENT}{UNSTABLE_MARK}{ordinal}"
    escaped = "".join(
        f"\\{char}" if char in ESCAPED_CHARS else char for char in " ".join(title.split())
    )
    leaf = escaped + (f"{ORDINAL_MARK}{ordinal}" if ordinal > 1 else "")
    return f"{parent_symbol}{TITLE_JOINER}{leaf}" if parent_symbol else TITLE_ROOT + leaf


# [L1] (Title, Callback) For A Registration Call; Title Is None When Not A Plain Literal
def _registration(call: TreeSitterNode) -> _Found | None:
    name = _registered_name(call.child_by_field_name("function"))
    arguments = call.child_by_field_name("arguments")
    if name is None or arguments is None or arguments.type != "arguments":
        return None
    args = [kid for kid in arguments.named_children if kid.type != "comment"]
    callback = next((arg for arg in args if arg.type in CALLBACK_NODES), None)
    if callback is None:
        return None
    if args[0].start_byte == callback.start_byte:
        return _Found(name if name.startswith(("before", "after")) else None, callback, None, call)
    return _Found(_literal_title(args[0]), callback, args[0], call)


# [L2] Root Name Of A Registration Callee (`it`, `it.skip`, `it.each(rows)`, `describe.skipIf(x)`)
def _registered_name(callee: TreeSitterNode | None) -> str | None:
    parts: list[str] = []
    unwrapped = False
    while callee is not None and callee.type in {"call_expression", "member_expression"}:
        if callee.type == "call_expression":
            unwrapped = True
            callee = callee.child_by_field_name("function")
            continue
        prop = callee.child_by_field_name("property")
        parts.append((prop.text or b"").decode("utf-8", errors="replace") if prop else "")
        callee = callee.child_by_field_name("object")
    if callee is None or callee.type != "identifier" or (unwrapped and not parts):
        return None
    root = (callee.text or b"").decode("utf-8", errors="replace")
    if root not in REGISTRATION_NAMES or not set(parts) <= REGISTRATION_MODIFIERS:
        return None
    return root


# [L3] Title Of A Plain String Or Substitution-Free Template; None For Anything Computed
def _literal_title(node: TreeSitterNode) -> str | None:
    if node.type not in {"string", "template_string"}:
        return None
    if any(kid.type == "template_substitution" for kid in node.named_children):
        return None
    text = (node.text or b"").decode("utf-8", errors="replace")
    return text[1:-1] if len(text) >= 2 else None
