"""CANON-01/call-depth narrow exemptions and single-chain reporting (pure CST/IR, zero I/O).

Three exemptions keep call-depth focused on real layering bugs:
  (a) Argparse handler root: in Python, the first hop out of a function with no direct in-file
      caller and an `argparse.Namespace` parameter (or `Namespace` when `argparse` is imported)
      is not counted.
  (b) One-statement pass-through wrapper: a hop into `return f(...)`, `return f(...) or <default>`
      (JS/TS `||`/`??`), or a single `try: return f(...)` / one `except` returning a fallback is
      not counted, and the wrapper is never reported itself.
  (c) Trivial leaf: a hop into a function with no local calls in the original call graph and at
      most 3 top-level statements (comments and Python docstrings ignored) is not counted.

When several functions share an over-limit chain, only the deepest function (closest to the leaf)
that still exceeds the limit on its own is reported.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock
from topdown.core.roles.accessor_shape import (
    IGNORED_BODY_NODES,
    IMPLICIT_VALUE_LANGUAGES,
    STATEMENT_CONTAINERS,
)
from topdown.core.roles.members import NO_VALUE_RETURN_TYPES, declared_return_type
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.rules.canon01_chains import ChainDepth, chain_depths
from topdown.core.ts_node import TreeSitterNode

TRIVIAL_LEAF_MAX_STATEMENTS = 3

_BODY_CONTAINERS: frozenset[str] = STATEMENT_CONTAINERS | {"compound_statement"}
_WRAPPER_BLOCKS: frozenset[str] = frozenset({"statements", "statement_list"})
_IGNORED_NODES: frozenset[str] = IGNORED_BODY_NODES | {"empty_statement"}
_CALL_NODES: frozenset[str] = frozenset({"call", "call_expression"})
_RETURN_NODES: frozenset[str] = frozenset({"return_statement", "return_expression"})
_HANDLER_NODES: frozenset[str] = frozenset({"except_clause", "catch_clause"})
_OPERATOR_EXPRESSIONS: frozenset[str] = frozenset(
    {
        "additive_expression",
        "multiplicative_expression",
        "comparison_expression",
        "equality_expression",
        "conjunction_expression",
        "disjunction_expression",
        "nil_coalescing_expression",
        "range_expression",
        "bitwise_operation",
        "infix_expression",
    }
)
_OR_OPERATORS: frozenset[bytes] = frozenset({b"or", b"||", b"??"})


class DepthFinding(NamedTuple):
    """One reported call-depth candidate after exemptions and chain deduplication."""

    entry: FunctionEntry
    key: FnKey
    depth: int
    over_limit: bool
    unknown: bool
    table: dict[FnKey, ChainDepth]


# Measure Call Depths With Exemptions And Keep Only The Deepest Over-Limit Node Per Chain
def find_depth_findings(
    block: ParsedBlock,
    functions: Sequence[FunctionEntry],
    call_graph: CallGraph,
    *,
    recursive: frozenset[FnKey],
    limit: int,
) -> list[DepthFinding]:
    keys: list[FnKey] = [(entry.name, entry.start_line) for entry in functions]
    called: set[FnKey] = set().union(*call_graph.values()) if call_graph else set()
    bodies = {
        key: _body_statements(block, entry) for entry, key in zip(functions, keys, strict=True)
    }
    pass_through = frozenset(
        key
        for entry, key in zip(functions, keys, strict=True)
        if _is_pass_through(block.spec.name, entry.node, bodies[key])
    )
    trivial_leaves = _trivial_leaf_keys(keys, call_graph, bodies)
    argparse_roots = _argparse_root_keys(block, functions, keys, called)
    effective = _contract_graph(keys, call_graph, pass_through, trivial_leaves)
    skipped = recursive | pass_through | trivial_leaves
    checked = [key for key in keys if key not in skipped]
    depths = chain_depths(checked, effective)
    candidates = _over_limit_candidates(
        functions, keys, depths, skipped=skipped, argparse_roots=argparse_roots, limit=limit
    )
    deepest = _deepest_keys({item.key for item in candidates}, effective)
    return [item for item in candidates if item.key in deepest]


# Functions With No Local Calls In The Original Graph And At Most Three Top-Level Statements
def _trivial_leaf_keys(
    keys: Sequence[FnKey],
    call_graph: CallGraph,
    bodies: dict[FnKey, list[TreeSitterNode] | None],
) -> frozenset[FnKey]:
    result: set[FnKey] = set()
    for key in keys:
        if call_graph.get(key):
            continue
        statements = bodies[key]
        if statements is not None and len(statements) <= TRIVIAL_LEAF_MAX_STATEMENTS:
            result.add(key)
    return frozenset(result)


# Python Root Functions Taking argparse.Namespace With No Direct In-File Caller
def _argparse_root_keys(
    block: ParsedBlock,
    functions: Sequence[FunctionEntry],
    keys: Sequence[FnKey],
    called: set[FnKey],
) -> frozenset[FnKey]:
    if block.spec.name != "python":
        return frozenset()
    has_argparse_import = any(name == "argparse" for _line, name in block.imports)
    return frozenset(
        key
        for entry, key in zip(functions, keys, strict=True)
        if key not in called and _has_namespace_param(entry.node, has_argparse_import)
    )


# Bypass Pass-Through Wrappers And Drop Edges Into Trivial Leaves
def _contract_graph(
    keys: Sequence[FnKey],
    call_graph: CallGraph,
    pass_through: frozenset[FnKey],
    trivial_leaves: frozenset[FnKey],
) -> CallGraph:
    return {
        key: set()
        if key in trivial_leaves
        else _contract_callees(call_graph.get(key, set()), call_graph, pass_through, trivial_leaves)
        for key in keys
    }


# Effective Non-Exempt Callees Reached Directly Or Through Pass-Through Wrappers
def _contract_callees(
    direct: set[FnKey],
    call_graph: CallGraph,
    pass_through: frozenset[FnKey],
    trivial_leaves: frozenset[FnKey],
) -> set[FnKey]:
    targets: set[FnKey] = set()
    seen: set[FnKey] = set()
    pending = list(direct)
    while pending:
        callee = pending.pop()
        if callee in seen or callee in trivial_leaves:
            continue
        seen.add(callee)
        if callee in pass_through:
            pending.extend(call_graph.get(callee, set()))
            continue
        targets.add(callee)
    return targets


# Collect Non-Skipped Functions Whose Effective Depth Exceeds The Limit Or Exhausted Budget
def _over_limit_candidates(
    functions: Sequence[FunctionEntry],
    keys: Sequence[FnKey],
    depths: dict[FnKey, ChainDepth],
    *,
    skipped: frozenset[FnKey],
    argparse_roots: frozenset[FnKey],
    limit: int,
) -> list[DepthFinding]:
    found: list[DepthFinding] = []
    for entry, key in zip(functions, keys, strict=True):
        if key in skipped:
            continue
        measured = depths[key]
        depth = max(0, measured.depth - 1) if key in argparse_roots else measured.depth
        over_limit = depth > limit or (depth == limit and measured.leaf_calls_local)
        if not over_limit and not measured.unknown:
            continue
        found.append(DepthFinding(entry, key, depth, over_limit, measured.unknown, depths))
    return found


# Retain Only Over-Limit Keys That Cannot Reach Another Over-Limit Key
def _deepest_keys(over_limit: set[FnKey], effective: CallGraph) -> frozenset[FnKey]:
    deepest: set[FnKey] = set()
    for key in over_limit:
        if not _reaches_other_flagged(key, over_limit, effective):
            deepest.add(key)
    return frozenset(deepest)


# Whether A Node Can Reach Any Distinct Flagged Node In The Effective Graph
def _reaches_other_flagged(start: FnKey, flagged: set[FnKey], effective: CallGraph) -> bool:
    seen: set[FnKey] = {start}
    pending = list(effective.get(start, set()))
    while pending:
        current = pending.pop()
        if current in flagged and current != start:
            return True
        if current in seen:
            continue
        seen.add(current)
        pending.extend(effective.get(current, set()))
    return False


# Whether A Function Matches One Of The Three Pass-Through Wrapper Shapes
def _is_pass_through(
    lang: str, fn_node: TreeSitterNode, statements: list[TreeSitterNode] | None
) -> bool:
    if statements is None or len(statements) != 1:
        return False
    statement = _unwrap_rust_return(lang, statements[0])
    if _is_return_call_or_or(statement):
        return True
    if _is_implicit_return_call(lang, fn_node, statement):
        return True
    return _is_try_return_fallback(statement)


# Return True For `return f(...)` Or `return f(...) or <default>`
def _is_return_call_or_or(statement: TreeSitterNode) -> bool:
    value = _return_value(statement)
    if value is None:
        return False
    if value.type in _CALL_NODES:
        return True
    if value.type not in ("boolean_operator", "binary_expression"):
        return False
    operator = value.child_by_field_name("operator")
    left = value.child_by_field_name("left")
    return operator is not None and operator.text in _OR_OPERATORS and _is_call_node(left)


# Return True For Rust/Swift Implicit Tail Call When A Non-Void Return Type Is Declared
def _is_implicit_return_call(lang: str, fn_node: TreeSitterNode, statement: TreeSitterNode) -> bool:
    if lang not in IMPLICIT_VALUE_LANGUAGES or statement.type not in _CALL_NODES:
        return False
    # Swift's Grammar Reads `a() + b()` As `(a() + b)()`; Such A Call Wraps An Operator Expression
    callee = next(iter(_real_children(statement)), None)
    if callee is not None and callee.type in _OPERATOR_EXPRESSIONS:
        return False
    declared = declared_return_type(fn_node)
    return declared is not None and declared not in NO_VALUE_RETURN_TYPES


# Return True For `try: return f(...)` With One `except`/`catch` Returning A Fallback
def _is_try_return_fallback(statement: TreeSitterNode) -> bool:
    if statement.type != "try_statement":
        return False
    clauses = _real_children(statement)
    if len(clauses) != 2:
        return False
    try_block, handler = clauses
    if handler.type not in _HANDLER_NODES:
        return False
    try_stmts = _unwrap_block(try_block)
    if try_stmts is None or len(try_stmts) != 1:
        return False
    try_value = _return_value(try_stmts[0])
    if not _is_call_node(try_value):
        return False
    handler_block = _handler_body(handler)
    handler_stmts = _unwrap_block(handler_block) if handler_block is not None else None
    return handler_stmts is not None and len(handler_stmts) == 1 and _is_return(handler_stmts[0])


# Top-Level Statements Of A Function Body (Comments, Empty Statements, Python Docstring Dropped)
def _body_statements(block: ParsedBlock, entry: FunctionEntry) -> list[TreeSitterNode] | None:
    body = entry.node.child_by_field_name("body")
    if body is None:
        return None
    if body.type not in _BODY_CONTAINERS:
        return [body]
    statements = _unwrap_block(body)
    if statements is None:
        return None
    if block.spec.name == "python" and _starts_with_docstring(statements):
        return statements[1:]
    return statements


# Unwrap A Block Container And Optional Single `statements`/`statement_list` Wrapper
def _unwrap_block(node: TreeSitterNode) -> list[TreeSitterNode] | None:
    if node.type not in _BODY_CONTAINERS:
        return None
    kids = [kid for kid in node.named_children if kid.type not in _IGNORED_NODES]
    while len(kids) == 1 and kids[0].type in _WRAPPER_BLOCKS:
        kids = [kid for kid in kids[0].named_children if kid.type not in _IGNORED_NODES]
    return kids


# Whether A Statement Sequence Begins With A Python Docstring Literal
def _starts_with_docstring(statements: Sequence[TreeSitterNode]) -> bool:
    if not statements or statements[0].type != "expression_statement":
        return False
    inner = _real_children(statements[0])
    return len(inner) == 1 and inner[0].type == "string"


# Unwrap Rust `expression_statement` Containing A Single `return_expression`
def _unwrap_rust_return(lang: str, statement: TreeSitterNode) -> TreeSitterNode:
    if lang != "rust" or statement.type != "expression_statement":
        return statement
    inner = _real_children(statement)
    if len(inner) == 1 and inner[0].type == "return_expression":
        return inner[0]
    return statement


# Extract The Returned Expression From A Return Statement, Or None
def _return_value(statement: TreeSitterNode) -> TreeSitterNode | None:
    is_return = statement.type in _RETURN_NODES or (
        statement.type == "control_transfer_statement"
        and bool(statement.children)
        and statement.children[0].text == b"return"
    )
    if not is_return:
        return None
    values = [kid for kid in statement.named_children if kid.type not in _IGNORED_NODES]
    return values[0] if len(values) == 1 else None


# Whether A Statement Is An Explicit Return Statement
def _is_return(statement: TreeSitterNode) -> bool:
    if statement.type in _RETURN_NODES:
        return True
    return (
        statement.type == "control_transfer_statement"
        and bool(statement.children)
        and statement.children[0].text == b"return"
    )


# Body Block Of An `except_clause` Or `catch_clause`
def _handler_body(handler: TreeSitterNode) -> TreeSitterNode | None:
    body = handler.child_by_field_name("body")
    if body is not None:
        return body
    return next((kid for kid in handler.named_children if kid.type in _BODY_CONTAINERS), None)


# Whether Any Parameter Annotation Is `argparse.Namespace` Or Imported `Namespace`
def _has_namespace_param(fn_node: TreeSitterNode, has_argparse_import: bool) -> bool:
    for param in parameter_nodes(fn_node):
        type_node = param.child_by_field_name("type")
        if type_node is None:
            continue
        annotation = type_node.text.decode("utf-8", "replace").strip().strip("\"'")
        if annotation == "argparse.Namespace":
            return True
        if annotation == "Namespace" and has_argparse_import:
            return True
    return False


# Non-Comment, Non-Empty Named Children Of A CST Node
def _real_children(node: TreeSitterNode) -> list[TreeSitterNode]:
    return [kid for kid in node.named_children if kid.type not in _IGNORED_NODES]


# Whether A Node Exists And Is A Call Expression
def _is_call_node(node: TreeSitterNode | None) -> bool:
    return node is not None and node.type in _CALL_NODES
