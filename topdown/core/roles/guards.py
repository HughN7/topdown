"""Roles for CANON-05/guard-clause: the if-statement shapes that an else-after-exit or a wrapping if
is read from. Each language maps its node types onto the roles below; the rule reads the tree
through them.

Roles:
- if_nodes: the node types of an if clause (Rust and value-position `if` are if_expression).
- consequence_field: the field that holds the if's body. None when the grammar leaves it unnamed
  (Swift: the first `statements` child after the condition).
- else_nodes: the node types of an else clause that holds the else branch. Empty when the else is
  not a node of its own (Go: the `alternative` field is the block itself).
- else_marker: the anonymous or named keyword that opens an else whose branch is the next named
  child (Swift `else`). None when the else is an else_nodes clause.
- sequence_nodes: the nodes whose named children are an ordered statement sequence (a block, a
  module, a function body). A statement's parent in this set means statement position.
- statement_wrappers: the statement nodes whose one named child is the statement's expression
  (Rust and Zig expression_statement), unwrapped before a jump or an if is read.

A language absent from GUARD_SHAPES is never flagged. The jump node types live in
roles/statements.py (JUMP_STATEMENT).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GuardShape:
    """One language's if-statement shape for the guard-clause rule."""

    if_nodes: frozenset[str]
    consequence_field: str | None
    else_nodes: frozenset[str]
    else_marker: str | None
    sequence_nodes: frozenset[str]
    statement_wrappers: frozenset[str]


_JS_SHAPE = GuardShape(
    if_nodes=frozenset({"if_statement"}),
    consequence_field="consequence",
    else_nodes=frozenset({"else_clause"}),
    else_marker=None,
    sequence_nodes=frozenset({"statement_block", "program"}),
    statement_wrappers=frozenset(),
)

GUARD_SHAPES: dict[str, GuardShape] = {
    "python": GuardShape(
        if_nodes=frozenset({"if_statement"}),
        consequence_field="consequence",
        else_nodes=frozenset({"else_clause"}),
        else_marker=None,
        sequence_nodes=frozenset({"block", "module"}),
        statement_wrappers=frozenset(),
    ),
    "typescript": _JS_SHAPE,
    "tsx": _JS_SHAPE,
    "javascript": _JS_SHAPE,
    "rust": GuardShape(
        if_nodes=frozenset({"if_expression"}),
        consequence_field="consequence",
        else_nodes=frozenset({"else_clause"}),
        else_marker=None,
        sequence_nodes=frozenset({"block"}),
        statement_wrappers=frozenset({"expression_statement"}),
    ),
    "swift": GuardShape(
        if_nodes=frozenset({"if_statement"}),
        consequence_field=None,
        else_nodes=frozenset(),
        else_marker="else",
        sequence_nodes=frozenset({"statements", "function_body"}),
        statement_wrappers=frozenset(),
    ),
    "go": GuardShape(
        if_nodes=frozenset({"if_statement"}),
        consequence_field="consequence",
        else_nodes=frozenset(),
        else_marker=None,
        sequence_nodes=frozenset({"block", "statement_list"}),
        statement_wrappers=frozenset(),
    ),
    "c": GuardShape(
        if_nodes=frozenset({"if_statement"}),
        consequence_field="consequence",
        else_nodes=frozenset({"else_clause"}),
        else_marker=None,
        sequence_nodes=frozenset({"compound_statement", "translation_unit"}),
        statement_wrappers=frozenset(),
    ),
    "zig": GuardShape(
        if_nodes=frozenset({"if_statement"}),
        consequence_field="body",
        else_nodes=frozenset({"else_clause"}),
        else_marker=None,
        sequence_nodes=frozenset({"block", "block_expression", "labeled_statement"}),
        statement_wrappers=frozenset({"expression_statement"}),
    ),
}
