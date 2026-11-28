"""LLM-08 helper: alpha-renamed structural skeleton of a leaf function (signature plus body)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

IDENT_BIND_TYPES = frozenset({"identifier", "simple_identifier"})
SKIP_DELIMS = frozenset({"(", ")", "[", "]", "{", "}", ",", ";"})
COMP_NODE_TYPES = frozenset(
    {"list_comprehension", "set_comprehension", "dictionary_comprehension", "generator_expression"}
)
COMP_CLAUSE_TYPES = frozenset({"for_in_clause", "if_clause"})
CLOSURE_NODE_TYPES = frozenset(
    {"lambda", "arrow_function", "function_expression", "closure_expression"}
)
LOOP_RHS_FIELDS = frozenset({"right", "collection", "value"})
LOOP_BODY_TYPES = frozenset({"block", "statement_block", "function_body", "statements"})
CLOSURE_PARAM_FIELDS = frozenset({"parameters", "parameter"})
SCOPED_BODY_TYPES = frozenset(
    {
        "statement_block",
        "catch_clause",
        "for_in_statement",
        "for_statement",
        "for_expression",
        "if_expression",
        "while_expression",
        "match_arm",
        "block",
        "function_body",
        "catch_block",
        "guard_statement",
        "if_statement",
    }
)
LOOP_HEADER_TYPES = frozenset(
    {"for_in_clause", "for_in_statement", "for_expression", "range_clause"}
)
BIND_SHADOW_FIELDS = frozenset(
    {
        ("for_in_clause", "left"),
        ("variable_declarator", "name"),
        ("for_in_statement", "left"),
        ("catch_clause", "parameter"),
        ("let_declaration", "pattern"),
        ("let_condition", "pattern"),
        ("for_expression", "pattern"),
        ("match_arm", "pattern"),
        ("property_declaration", "name"),
        ("for_statement", "item"),
        ("catch_block", "error"),
        ("guard_statement", "bound_identifier"),
        ("if_statement", "bound_identifier"),
        ("short_var_declaration", "left"),
        ("var_spec", "name"),
        ("range_clause", "left"),
    }
)
BIND_ASSIGN_FIELDS = frozenset(
    {
        ("assignment", "left"),
        ("for_statement", "left"),
        ("as_pattern", "alias"),
        ("named_expression", "name"),
    }
)
BIND_DEFAULT_FIELDS = frozenset(
    {
        ("default_parameter", "value"),
        ("typed_default_parameter", "value"),
        ("required_parameter", "value"),
        ("optional_parameter", "value"),
        ("assignment_pattern", "right"),
        ("object_assignment_pattern", "right"),
    }
)
BIND_CONTAINERS = frozenset(
    {
        "pattern_list",
        "tuple_pattern",
        "list_pattern",
        "list_splat_pattern",
        "dictionary_splat_pattern",
        "parenthesized_expression",
        "as_pattern_target",
        "splat_pattern",
        "typed_parameter",
        "default_parameter",
        "typed_default_parameter",
        "object_pattern",
        "array_pattern",
        "rest_pattern",
        "pair_pattern",
        "object_assignment_pattern",
        "assignment_pattern",
        "required_parameter",
        "optional_parameter",
        "struct_pattern",
        "field_pattern",
        "slice_pattern",
        "tuple_struct_pattern",
        "ref_pattern",
        "mut_pattern",
        "captured_pattern",
        "or_pattern",
        "remaining_field_pattern",
        "match_pattern",
        "parameter",
        "pattern",
        "value_binding_pattern",
        "expression_list",
        "parameter_declaration",
        "variadic_parameter_declaration",
        "lambda_parameters",
        "formal_parameters",
        "closure_parameters",
    }
)
PLAIN_OPS = frozenset({"AST", "LIT"})


class Signature(NamedTuple):
    """Async flag, parameter shape tokens, (target, default) pairs, and body statements."""

    is_async: bool
    param_shape: tuple[str, ...]
    param_ops: tuple[tuple[TreeSitterNode, TreeSitterNode | None], ...]
    body_stmts: tuple[TreeSitterNode, ...]


class Op(NamedTuple):
    """One pending walker step: visit/bind a node, or emit a literal token / scope pop."""

    kind: str
    node: TreeSitterNode | None
    field: str | None
    emit: tuple[object, ...] = ()


@dataclass
class _Walker:
    """Mutable state of one skeleton walk (tokens, rename environment, scopes, counters)."""

    spec: LanguageSpec
    source: bytes
    tokens: list[object] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    scopes: list[dict[str, str | None]] = field(default_factory=lambda: [{}])
    counters: list[int] = field(default_factory=lambda: [0, 0])
    stack: list[Op] = field(default_factory=list)

    # [L1] Process Pending Ops Until The Stack Is Empty
    def run(self) -> None:
        while self.stack:
            self.step(self.stack.pop())

    # [L2] Handle One Op: Emit, Pop Scope, Skip Trivia, Rename A Leaf, Or Open A Node
    def step(self, op: Op) -> None:
        if op.kind == "EMIT":
            self.tokens.append(op.emit)
        elif op.kind == "POP":
            self._pop_scope()
        elif op.node is not None and not self._is_trivia(op.node):
            if not self._leaf(op, op.node):
                self._open(op, op.node)

    # [L3] Restore The Rename Environment When A Scope Closes
    def _pop_scope(self) -> None:
        saved = self.scopes.pop()
        kept = {name: bound for name, bound in self.env.items() if name not in saved}
        self.env = kept | {name: bound for name, bound in saved.items() if bound is not None}

    # [L3] Comments And Punctuation Never Reach The Skeleton
    def _is_trivia(self, node: TreeSitterNode) -> bool:
        return node.type in self.spec.comment_nodes or (
            not node.is_named and node.type in SKIP_DELIMS
        )

    # [L3] Text Of A Node
    def _text(self, node: TreeSitterNode) -> str:
        return self.source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")

    # [L2] Emit Tokens For Identifiers, Shorthands, And Childless Nodes; False To Descend
    def _leaf(self, op: Op, node: TreeSitterNode) -> bool:
        spec = self.spec
        raw = self._text(node)
        if node.type in spec.shorthand_nodes and op.kind == "AST":
            self.tokens.append((op.field, node.type, raw, self.env.get(raw, raw)))
        elif node.type in (IDENT_BIND_TYPES | spec.shorthand_nodes) and op.kind not in PLAIN_OPS:
            self._bind(op, node, raw)
        elif node.type in IDENT_BIND_TYPES and op.kind == "AST":
            self.tokens.append((op.field, "ID", self.env.get(raw, raw)))
        elif not node.children:
            self.tokens.append((op.field, node.type, raw))
        elif op.kind not in PLAIN_OPS and node.type not in BIND_CONTAINERS:
            self.stack.append(Op("AST", node, op.field))
        else:
            return False
        return True

    # [L3] Bind A Parameter/Variable Name To A Fresh Placeholder Unless Already Bound
    def _bind(self, op: Op, node: TreeSitterNode, raw: str) -> None:
        scope = self.env if op.kind == "BIND_A" else self.scopes[-1]
        if raw not in scope:
            prefix, index = ("$p", 0) if op.kind == "BIND_P" else ("$v", 1)
            self.scopes[-1][raw] = self.env.get(raw)
            self.env[raw] = f"{prefix}{self.counters[index]}"
            self.counters[index] += 1
        if node.type in self.spec.shorthand_nodes:
            self.tokens.append((op.field, node.type, raw, self.env[raw]))
        else:
            self.tokens.append((op.field, "ID", self.env[raw]))

    # [L2] Open A Compound Node: Emit OPEN, Schedule CLOSE (+ POP), Queue Tagged Children
    def _open(self, op: Op, node: TreeSitterNode) -> None:
        spec = self.spec
        scoped = node.type in (COMP_NODE_TYPES | CLOSURE_NODE_TYPES) or (
            spec.name != "python" and node.type in SCOPED_BODY_TYPES
        )
        has_scope = op.kind == "AST" and scoped
        if has_scope:
            self.scopes.append({})
        self.tokens.append((op.field, "OPEN", node.type))
        self.stack.append(Op("EMIT", None, None, ("CLOSE", node.type)))
        if has_scope:
            self.stack.append(Op("POP", None, None))
        ordered = _ordered_children(node, spec)
        self.stack.extend(
            Op(_child_kind(op.kind, node, name, child=child, spec=spec), child, name)
            for name, child in reversed(ordered)
        )


# [L0] Alpha-Renamed Token Skeleton Of A Function; Empty Tuple When It Has No Body
def normalize_leaf_skeleton(
    fn_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec, *, sig: Signature
) -> tuple[object, ...]:
    if not sig.body_stmts and fn_node.child_by_field_name("body") is None:
        return ()
    walker = _Walker(spec, source_bytes)
    walker.tokens.append(("SIG", sig.is_async, len(sig.param_ops), sig.param_shape))
    walker.stack = _initial_stack(sig)
    walker.run()
    return tuple(walker.tokens)


# [L1] Starting Stack: Parameters Bound First, END_SIG, Then The Body Statements In Order
def _initial_stack(sig: Signature) -> list[Op]:
    param_ops: list[Op] = []
    for target, default in reversed(sig.param_ops):
        param_ops.append(
            Op("EMIT", None, None, ("NO_DEFAULT",))
            if default is None
            else Op("AST", default, "default")
        )
        param_ops.append(Op("BIND_P", target, "param"))
    body = [Op("AST", stmt, "stmt") for stmt in reversed(sig.body_stmts)]
    return [*body, Op("EMIT", None, None, ("END_SIG",)), *param_ops]


# [L2] Children Of A Node As (field, child) Pairs, Reordered So Bindings Precede Their Uses
def _ordered_children(
    node: TreeSitterNode, spec: LanguageSpec
) -> Sequence[tuple[str | None, TreeSitterNode]]:
    rows = [(node.field_name_for_child(idx), child) for idx, child in enumerate(node.children)]
    is_loop = node.type in LOOP_HEADER_TYPES or (
        node.type == "for_statement" and spec.name in {"python", "swift"}
    )
    if node.type in COMP_NODE_TYPES:
        return sorted(rows, key=lambda row: 0 if row[1].type in COMP_CLAUSE_TYPES else 1)
    if node.type in CLOSURE_NODE_TYPES:
        return sorted(rows, key=lambda row: 0 if row[0] in CLOSURE_PARAM_FIELDS else 1)
    if is_loop:
        return sorted(rows, key=_loop_order)
    return rows


# [L3] Sort Key For Loop Headers: Iterated Expression First, Body Last
def _loop_order(row: tuple[str | None, TreeSitterNode]) -> int:
    name, child = row
    return int(name not in LOOP_RHS_FIELDS) + 2 * int(
        name == "body" or child.type in LOOP_BODY_TYPES
    )


# [L2] How A Child Is Visited Given Its Parent's Mode: Literal, Plain, Inherited, Or Binding
def _child_kind(
    kind: str,
    parent: TreeSitterNode,
    name: str | None,
    *,
    child: TreeSitterNode,
    spec: LanguageSpec,
) -> str:
    if _is_literal_child(kind, parent, name, child=child, keys=spec.member_key_fields):
        return "LIT"
    if kind != "AST":
        return "AST" if (parent.type, name) in BIND_DEFAULT_FIELDS else kind
    is_closure_param = parent.type in CLOSURE_NODE_TYPES and name in CLOSURE_PARAM_FIELDS
    if (parent.type, name) in BIND_SHADOW_FIELDS or is_closure_param:
        return "BIND_S"
    return "BIND_A" if (parent.type, name) in BIND_ASSIGN_FIELDS else "AST"


# [L3] Child Whose Text Is A Member Key, Type Annotation, Or Inside A Literal Context
def _is_literal_child(
    kind: str,
    parent: TreeSitterNode,
    name: str | None,
    *,
    child: TreeSitterNode,
    keys: frozenset[str],
) -> bool:
    if kind == "LIT" or name == "type" or f"{parent.type}.{name}" in keys:
        return True
    return name in keys and child.type in IDENT_BIND_TYPES
