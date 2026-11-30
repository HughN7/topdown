"""CANON-05/guard-clause: the warn rule over two detectors (pure; BLOCK_RULES registers it).

Two shapes make "early returns strongly preferred" checkable:

- An else after a branch that always exits: an if in statement position (its parent is a statement
  sequence or a statement wrapper) with one plain else, whose consequence's last statement is a
  jump (return, throw, continue, break). An else-if chain, a Python elif and a value-position if
  (`let v = if c { 1 } else { 2 }`) are not flagged.
- A function body that is one wrapping if: no else, and a consequence of two or more statements or
  one nested if. Comments and a leading Python docstring are not statements.

The node shapes come from roles/guards.py (GUARD_SHAPES) and roles/statements.py (JUMP_STATEMENT).
A language absent from GUARD_SHAPES returns no findings. Code the parser could not read is not
checked: an if with an ERROR node inside it, or a function whose tree has one, is skipped (the
has_error gate of canon05_flow.check_nested_fn).
"""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.lang_adapters import adapter_for
from topdown.core.models import FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.guards import GUARD_SHAPES, GuardShape
from topdown.core.roles.statements import JUMP_STATEMENT, PAYLOAD_CAPTURE
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

# Python's elif is a clause beside the if's else, so an if holding one is an else-if chain.
CHAIN_CLAUSES = frozenset({"elif_clause"})
DOCSTRING_LANGUAGE = "python"
ELSE_MESSAGE = (
    "else after a branch that always exits (return/throw/break/continue) "
    "-> drop the else and un-indent its body."
)


# [L0] CANON-05/guard-clause: An Else After An Always-Exiting Branch, Or A Body That Is One If
def check_guard_clause(block: ParsedBlock) -> RuleOutcome:
    remedy = adapter_for(block.spec.name).guard_remedy
    found = [
        Violation(block.file_path, line, "CANON-05", ELSE_MESSAGE, "guard-clause")
        for line in else_after_exit_lines(block)
    ]
    found.extend(
        Violation(
            block.file_path,
            line,
            "CANON-05",
            f"'{name}' wraps its whole body in one if -> {remedy}.",
            "guard-clause",
        )
        for line, name in wrapping_if_findings(block)
    )
    return RuleOutcome(tuple(sorted(found, key=lambda entry: entry.line)), frozenset())


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(RuleSpec("CANON-05", "guard-clause"), check_guard_clause),
)


# [L1] Lines Of Plain Elses After An Always-Exiting Consequence, Statement-Position Ifs Only
def else_after_exit_lines(block: ParsedBlock) -> list[int]:
    shape = GUARD_SHAPES.get(block.spec.name)
    if shape is None:
        return []
    lines: list[int] = []
    for node in _statement_ifs(block.root_node, shape):
        # has_error reaches the if's consequence and else branch, so one check covers both.
        if node.has_error:
            continue
        anchor = _plain_else(block, shape, node)
        consequence = _consequence(node, shape)
        if anchor is not None and consequence is not None and _exits(block, shape, consequence):
            lines.append(anchor.start_point[0] + 1)
    return sorted(lines)


# [L1] (Line, Name) Of Each Function Whose Body Is One Wrapping If With A Multi-Statement Body
def wrapping_if_findings(block: ParsedBlock) -> list[tuple[int, str]]:
    shape = GUARD_SHAPES.get(block.spec.name)
    if shape is None:
        return []
    found = [
        (line, entry.name)
        for entry in (*block.top_functions, *block.member_functions)
        # A has_error function is a partial tree; error recovery can wrap a clean body in one if.
        if not entry.node.has_error and (line := _wrapping_if_line(block, shape, entry)) is not None
    ]
    return sorted(found)


# [L2] If Nodes In Statement Position: Their Parent Is A Statement Sequence Or A Statement Wrapper
def _statement_ifs(root: TreeSitterNode, shape: GuardShape) -> list[TreeSitterNode]:
    positions = shape.sequence_nodes | shape.statement_wrappers
    found: list[TreeSitterNode] = []
    stack = [root]
    while stack:
        node = stack.pop()
        parent = node.parent
        if node.type in shape.if_nodes and parent is not None and parent.type in positions:
            found.append(node)
        stack.extend(node.named_children)
    return found


# [L2] Line Of A Function's Wrapping If, Or None When Its Body Is Not One Wrapping If
def _wrapping_if_line(block: ParsedBlock, shape: GuardShape, entry: FunctionEntry) -> int | None:
    body = entry.node.child_by_field_name("body")
    if body is None:
        return None
    statements = _without_docstring(
        block.spec.name, _statements(body, shape, block.spec.comment_nodes)
    )
    if len(statements) != 1:
        return None
    node = _unwrap(statements[0], shape)
    if node.type not in shape.if_nodes or _has_else(node, shape):
        return None
    consequence = _consequence(node, shape)
    if consequence is None:
        return None
    inner = _statements(consequence, shape, block.spec.comment_nodes)
    holds_work = len(inner) >= 2 or (
        len(inner) == 1 and _unwrap(inner[0], shape).type in shape.if_nodes
    )
    return node.start_point[0] + 1 if holds_work else None


# [L2] The Anchor Of An If's Plain Else (Not An Else-If, Elif Chain Or Capture), Or None
def _plain_else(
    block: ParsedBlock, shape: GuardShape, node: TreeSitterNode
) -> TreeSitterNode | None:
    if any(child.type in CHAIN_CLAUSES for child in node.named_children):
        return None
    found = _else_branch(node, shape)
    if found is None:
        return None
    anchor, branch = found
    captures = PAYLOAD_CAPTURE.get(block.spec.name, frozenset())
    if any(child.type in shape.if_nodes or child.type in captures for child in branch):
        return None
    return anchor


# [L3] The If's Consequence: The Shape's Named Field, Else The First Sequence Child Before Its Else
def _consequence(node: TreeSitterNode, shape: GuardShape) -> TreeSitterNode | None:
    if shape.consequence_field is not None:
        return node.child_by_field_name(shape.consequence_field)
    for child in node.children:
        if child.type == shape.else_marker:
            return None
        if child.type in shape.sequence_nodes:
            return child
    return None


# [L2] Whether A Consequence Always Exits: Its Last Statement, Unwrapped, Is A Jump
def _exits(block: ParsedBlock, shape: GuardShape, consequence: TreeSitterNode) -> bool:
    statements = _statements(consequence, shape, block.spec.comment_nodes)
    if not statements:
        return False
    jumps = JUMP_STATEMENT.get(block.spec.name, frozenset())
    return _unwrap(statements[-1], shape).type in jumps


# [L3] A Function Body's Statements Without A Leading Python Docstring
def _without_docstring(language: str, statements: list[TreeSitterNode]) -> list[TreeSitterNode]:
    if language != DOCSTRING_LANGUAGE or not statements:
        return statements
    first = statements[0]
    is_docstring = first.type == "expression_statement" and [
        child.type for child in first.named_children
    ] == ["string"]
    return statements[1:] if is_docstring else statements


# [L3] Whether An If Has Any Else: An Alternative Field, Or An Else Clause Or Marker Child
def _has_else(node: TreeSitterNode, shape: GuardShape) -> bool:
    if node.child_by_field_name("alternative") is not None:
        return True
    return any(
        child.type in shape.else_nodes or child.type == shape.else_marker for child in node.children
    )


# [L3] An If's Else Anchor And The Branch Nodes It Opens, Or None When It Has No Else
def _else_branch(
    node: TreeSitterNode, shape: GuardShape
) -> tuple[TreeSitterNode, list[TreeSitterNode]] | None:
    children = node.children
    for index, child in enumerate(children):
        if child.type in shape.else_nodes:
            return child, list(child.named_children)
        if shape.else_marker is not None and child.type == shape.else_marker:
            return child, [kid for kid in children[index + 1 :] if kid.is_named][:1]
    alternative = node.child_by_field_name("alternative")
    return None if alternative is None else (alternative, [alternative])


# [L3] Statements Of A Branch: A Sequence Node's Named Children Minus Comments, Else The Node Alone
def _statements(
    node: TreeSitterNode, shape: GuardShape, comment_nodes: frozenset[str]
) -> list[TreeSitterNode]:
    if node.type not in shape.sequence_nodes:
        return [node]
    current = node
    while True:
        kids = [kid for kid in current.named_children if kid.type not in comment_nodes]
        if len(kids) == 1 and kids[0].type in shape.sequence_nodes:
            current = kids[0]
            continue
        return kids


# [L3] A Statement Unwrapped From Its Expression Wrapper (Rust and Zig expression_statement)
def _unwrap(node: TreeSitterNode, shape: GuardShape) -> TreeSitterNode:
    if node.type not in shape.statement_wrappers:
        return node
    inner: Sequence[TreeSitterNode] = node.named_children
    return inner[-1] if inner else node
