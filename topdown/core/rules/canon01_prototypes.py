"""CANON-01/order for C: a caller above its callee needs a prototype above the caller.

C has no hoisting, so top-down order is spelled with a block of prototypes after the includes.
A callee defined below its caller is fine when a body-less declaration of it sits above the
caller, and flagged otherwise. A callee defined above its caller keeps the flat bottom-up message.
"""

from __future__ import annotations

from topdown.core.ir.c_declarators import c_function_parts
from topdown.core.ir.nodes import node_text
from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock, Violation
from topdown.core.ts_node import TreeSitterNode

MISSING_PROTOTYPE_MESSAGE = (
    "'{name}' calls '{callee}' defined below it with no prototype above "
    "-> add a prototype in the block after the includes."
)


# [L0] Prototype-Aware Order Findings For One Caller: Callees Defined Below It Without A Prototype
def missing_prototype_violations(
    block: ParsedBlock, entry: FunctionEntry, edges: CallGraph, starts: dict[FnKey, int]
) -> list[Violation]:
    if block.spec.name != "c":
        return []
    key: FnKey = (entry.name, entry.start_line)
    prototyped = _prototype_lines(block)
    found: list[Violation] = []
    for callee in sorted(edges.get(key, set())):
        if callee == key or starts[callee] <= entry.start_line:
            continue
        declared = prototyped.get(callee[0], ())
        if not any(line < entry.start_line for line in declared):
            message = MISSING_PROTOTYPE_MESSAGE.format(name=entry.name, callee=callee[0])
            found.append(Violation(block.file_path, entry.start_line, "CANON-01", message, "order"))
    return found


# [L2] Line Of Every File-Scope Function Prototype, By Function Name
def _prototype_lines(block: ParsedBlock) -> dict[str, tuple[int, ...]]:
    lines: dict[str, list[int]] = {}
    for node in _file_scope_declarations(block.root_node):
        name_node = c_function_parts(node)[0]
        if name_node is not None:
            lines.setdefault(node_text(block.source_bytes, name_node), []).append(
                node.end_point[0] + 1
            )
    return {name: tuple(found) for name, found in lines.items()}


# [L3] Top-Level Declarations, Looking Through Preprocessor Conditionals (`#ifdef` Blocks)
def _file_scope_declarations(root: TreeSitterNode) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack = list(root.named_children)
    while stack:
        node = stack.pop()
        if node.type == "declaration":
            found.append(node)
        elif node.type.startswith("preproc_"):
            stack.extend(node.named_children)
    return found
