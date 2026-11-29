"""LLM-03 vague-name scope gate: a vague binding is flagged only when its scope is long enough.

A binding's scope runs from the binding to the last line of its enclosing scope owner (the file,
for a module-level binding). Scopes of 15 code lines or fewer are readable at a glance, so their
vague names are exempt. A parameter of an IMPOSED_SIGNATURE function is exempt at any length: the
author cannot rename it. Code lines are non-blank, non-comment lines, with the owner's docstring
excluded, as CANON-01 counts them. The single-char rule does not use this gate.
"""

from __future__ import annotations

from itertools import accumulate

from topdown.core.models import ParsedBlock
from topdown.core.roles.binding_scope import enclosing_scope, is_signature_binding, scope_body
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.rules.canon01_size import docstring_lines
from topdown.core.rules.canon03_walk import line_of
from topdown.core.ts_node import TreeSitterNode

MAX_SHORT_SCOPE_CODE_LINES = 15


# [L0] Running Code-Line Count: Entry n Counts The Code Lines Among Lines 1..n Of The Block
def code_line_prefix(block: ParsedBlock) -> tuple[int, ...]:
    flags = [0, *(_code_flag(block, number) for number in range(1, len(block.raw_lines) + 1))]
    return tuple(accumulate(flags))


# [L0] Whether A Vague Binding Is Exempt Because Its Scope Is Short Or It Is An Imposed Parameter
def vague_scope_exempt(block: ParsedBlock, prefix: tuple[int, ...], node: TreeSitterNode) -> bool:
    owner = enclosing_scope(block.spec.name, node)
    body = block.root_node if owner is None else scope_body(owner)
    last = len(block.raw_lines) if owner is None else owner.end_point[0] + 1
    span = _code_span(block, prefix, body, first=line_of(node), last=last)
    if span <= MAX_SHORT_SCOPE_CODE_LINES:
        return True
    if owner is None:
        return False
    return is_signature_binding(owner, node) and imposition_of(block, owner) is not Imposition.NONE


# [L1] Code Lines From First To Last Inclusive, Minus The Scope Body's Docstring Code Lines
def _code_span(
    block: ParsedBlock,
    prefix: tuple[int, ...],
    body: TreeSitterNode | None,
    *,
    first: int,
    last: int,
) -> int:
    last = min(last, len(block.raw_lines))
    docstring = docstring_lines(block, body) if body is not None else frozenset()
    inside = sum(1 for line in docstring if first <= line <= last and _is_code(block, line))
    return prefix[last] - prefix[first - 1] - inside


# [L2] One Line's Code Flag As A Count: 1 For A Non-Blank, Non-Comment Line, Else 0
def _code_flag(block: ParsedBlock, number: int) -> int:
    return 1 if _is_code(block, number) else 0


# [L3] Whether One-Based Line Number Holds Code: Not A Comment Line And Not Blank
def _is_code(block: ParsedBlock, number: int) -> bool:
    return number not in block.comment_lines and bool(block.raw_lines[number - 1].strip())
