"""Roles for CANON-05/complex-comprehension: a comprehension, and an iterator adapter method chain.

Each role's per-language node names and method names are data in this module; the rule code reads
them through the role, never by language name.

Roles:
- COMPREHENSION: a comprehension expression (list, set, dict or generator) with the node type of
  its for clause and its if clause. Only Python has comprehension syntax.
- ITERATOR_CHAIN: a method call `receiver.method(..)` whose callee is a member access. The chain
  counts the calls whose method name is an iterator adapter. Rust, TypeScript, JavaScript and Swift.
"""

from __future__ import annotations

from typing import NamedTuple


class ComprehensionShape(NamedTuple):
    """Node types of a comprehension: the expression, and its for and if clause children."""

    nodes: frozenset[str]
    for_clause: str
    if_clause: str


class ChainShape(NamedTuple):
    """Node types of a method call: the call, its callee member access, and the adapter names."""

    call: str
    member: str
    adapters: frozenset[str]


# Iterator adapter method names a chain counts. Swift's `enumerated()` is listed for Swift alone.
SHARED_ADAPTERS = frozenset(
    {
        "map",
        "filter",
        "flat_map",
        "flatMap",
        "compactMap",
        "fold",
        "reduce",
        "zip",
        "enumerate",
        "filter_map",
        "take_while",
        "skip",
        "chain",
    }
)

COMPREHENSION_SHAPES: dict[str, ComprehensionShape] = {
    "python": ComprehensionShape(
        nodes=frozenset(
            {
                "list_comprehension",
                "set_comprehension",
                "dictionary_comprehension",
                "generator_expression",
            }
        ),
        for_clause="for_in_clause",
        if_clause="if_clause",
    ),
}

ITERATOR_CHAIN_SHAPES: dict[str, ChainShape] = {
    "rust": ChainShape("call_expression", "field_expression", SHARED_ADAPTERS),
    "typescript": ChainShape("call_expression", "member_expression", SHARED_ADAPTERS),
    "tsx": ChainShape("call_expression", "member_expression", SHARED_ADAPTERS),
    "javascript": ChainShape("call_expression", "member_expression", SHARED_ADAPTERS),
    "swift": ChainShape(
        "call_expression", "navigation_expression", SHARED_ADAPTERS | {"enumerated"}
    ),
}
