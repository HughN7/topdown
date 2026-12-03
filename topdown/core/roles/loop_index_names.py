"""LOOP_INDEX_NAME role: i, j or k declared in a loop header (allow_loop_index_names).

A header declares a name when it sits in the pattern a loop head binds (for-in/for-of target,
Python `for` and comprehension target, Rust `for pat in`, Swift `for x in`, Go `range` target) or in
the init clause of a 3-clause loop (`for (let i = 0; ...)`, Go `for i := 0; ...`, C), or in a Zig
`for` capture. Body variables, closure parameters, function parameters and counters declared before
a `while` are not header names. The data below names each grammar's node types and fields.
"""

from __future__ import annotations

from topdown.core.roles.loop_bindings import CLOSURE_NODES
from topdown.core.ts_node import TreeSitterNode

LOOP_INDEX_NAMES = frozenset({"i", "j", "k"})
_JS_HEADER_FIELDS = {"for_in_statement": "left", "for_statement": "initializer"}
# Loop node type -> field holding the declared names, per language
HEADER_FIELDS: dict[str, dict[str, str]] = {
    "python": {"for_statement": "left", "for_in_clause": "left"},
    "typescript": _JS_HEADER_FIELDS,
    "tsx": _JS_HEADER_FIELDS,
    "javascript": _JS_HEADER_FIELDS,
    "rust": {"for_expression": "pattern"},
    "swift": {"for_statement": "item"},
    "go": {"range_clause": "left", "for_clause": "initializer"},
    "c": {"for_statement": "initializer"},
}
# Zig puts the captures of a `for` in a `payload` child instead of a field
ZIG_LOOP_NODE = "for_statement"
ZIG_CAPTURES = "payload"


# [L1] Whether A Declared Name Is An i/j/k Declared In A Loop Header
def is_loop_index_name(language: str, name: str, node: TreeSitterNode) -> bool:
    if name not in LOOP_INDEX_NAMES:
        return False
    current = node.parent
    while current is not None:
        if current.type in CLOSURE_NODES or "function" in current.type or "lambda" in current.type:
            return False  # a name declared inside a closure or function is not the header's own
        header = _header_of(language, current)
        if header is not None and header.start_byte <= node.start_byte < header.end_byte:
            return True
        current = current.parent
    return False


# [L2] The Part Of A Loop Node That Declares Names (None: not a loop node, or no such part)
def _header_of(language: str, loop: TreeSitterNode) -> TreeSitterNode | None:
    if language == "zig":
        if loop.type != ZIG_LOOP_NODE:
            return None
        return next((kid for kid in loop.named_children if kid.type == ZIG_CAPTURES), None)
    field = HEADER_FIELDS.get(language, {}).get(loop.type)
    return None if field is None else loop.child_by_field_name(field)
