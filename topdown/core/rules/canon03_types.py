"""CANON-03 type rules: tuple-width, generic-depth, and chained type-laundering casts."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, TypeComplexity, Violation
from topdown.core.roles.lane4 import GLOBAL_CHAIN_OPERANDS, PLATFORM_GLOBAL_ROOTS
from topdown.core.rules.canon03_measure import collect_type_nodes, measure_type
from topdown.core.rules.canon03_walk import block_functions, iter_nodes, line_of, violation_at
from topdown.core.rules.rule_types import BlockRule, PlainBlockRule
from topdown.core.testing_scope import is_test_path
from topdown.core.ts_node import TreeSitterNode

MAX_TUPLE_WIDTH = 3
MAX_GENERIC_DEPTH = 3
TUPLE_SPEC = RuleSpec("CANON-03", "tuple-width")
DEPTH_SPEC = RuleSpec("CANON-03", "generic-depth")
LAUNDER_SPEC = RuleSpec("CANON-03", "type-laundering")
CAST_NODES = frozenset({"as_expression", "type_assertion"})
CAST_TARGETS = frozenset({"predefined_type", "type_identifier", "identifier"})
LAUNDERED_NAMES = frozenset({b"unknown", b"any"})
LAUNDER_MESSAGE = (
    "Chained type cast via 'unknown'/'any' launders static type safety -> validate or decode "
    "at the boundary instead."
)


# [L0] CANON-03/tuple-width For Anonymous Tuples Wider Than 3 Elements
def check_tuple_width(block: ParsedBlock) -> RuleOutcome:
    found = tuple(
        violation_at(
            block,
            line,
            TUPLE_SPEC,
            message=f"Anonymous tuple type has {measured.max_tuple_width} elements "
            f"(max {MAX_TUPLE_WIDTH}) -> extract a NamedTuple/dataclass/interface/struct.",
        )
        for line, measured in _measured_types(block)
        if measured.max_tuple_width > MAX_TUPLE_WIDTH
    )
    return RuleOutcome(found, frozenset())


# [L0] CANON-03/generic-depth For Inline Generics Nested Deeper Than 2 Levels
def check_generic_depth(block: ParsedBlock) -> RuleOutcome:
    found = tuple(
        violation_at(
            block,
            line,
            DEPTH_SPEC,
            message=f"Inline generic type nesting depth {measured.max_depth} "
            f"(max {MAX_GENERIC_DEPTH}) -> extract a named type alias or domain type.",
        )
        for line, measured in _measured_types(block)
        if measured.max_tuple_width <= MAX_TUPLE_WIDTH and measured.max_depth > MAX_GENERIC_DEPTH
    )
    return RuleOutcome(found, frozenset())


# [L0] CANON-03/type-laundering For `x as unknown as T` And `<T><any>x` Chains (TS/TSX, Not Tests)
def check_type_laundering(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if block.spec.name not in {"typescript", "tsx"} or is_test_path(block.file_path, config):
        return RuleOutcome((), frozenset())
    hidden: set[tuple[int, int]] = set()
    found: list[Violation] = []
    for node in iter_nodes(block.root_node):
        if node.type not in CAST_NODES or (node.start_byte, node.end_byte) in hidden:
            continue
        inner = _laundered_inner_cast(block, node)
        if inner is None:
            continue
        hidden.add((inner.start_byte, inner.end_byte))
        found.append(violation_at(block, line_of(node), LAUNDER_SPEC, message=LAUNDER_MESSAGE))
    return RuleOutcome(tuple(found), frozenset())


# [L1] (line, measured complexity) For Every Annotation Root Inside The Block's Functions
def _measured_types(block: ParsedBlock) -> list[tuple[int, TypeComplexity]]:
    roots = {
        type_node.start_byte: type_node
        for entry in block_functions(block)
        for type_node in collect_type_nodes(entry.node, block.spec)
    }
    return [
        (line_of(root), measure_type(root, block.source_bytes, block.spec))
        for root in roots.values()
    ]


# [L1] Inner cast of `(operand as unknown/any) as T` when it targets unknown/any, else None
def _laundered_inner_cast(block: ParsedBlock, cast: TreeSitterNode) -> TreeSitterNode | None:
    operand = _cast_operand(cast)
    while operand is not None and operand.type == "parenthesized_expression":
        operand = operand.named_children[0] if operand.named_children else None
    if operand is None or operand.type not in CAST_NODES:
        return None
    target = _cast_target(operand)
    if target is None or target.type not in CAST_TARGETS:
        return None
    raw = block.source_bytes[target.start_byte : target.end_byte]
    if raw not in LAUNDERED_NAMES or _is_global_rooted(block, _cast_operand(operand)):
        return None
    return operand


# [L2] Whether A Value Expression Is Reached From A Platform Global (globalThis, window, navigator)
def _is_global_rooted(block: ParsedBlock, value: TreeSitterNode | None) -> bool:
    current = value
    while current is not None and current.type in GLOBAL_CHAIN_OPERANDS:
        current = _chain_child(current, GLOBAL_CHAIN_OPERANDS[current.type])
    if current is None or current.type != "identifier":
        return False
    return block.source_bytes[current.start_byte : current.end_byte] in PLATFORM_GLOBAL_ROOTS


# [L3] Child Node Holding A Pass-Through Expression's Value (named field, or first named child)
def _chain_child(node: TreeSitterNode, field: str | None) -> TreeSitterNode | None:
    if field is not None:
        return node.child_by_field_name(field)
    return node.named_children[0] if node.named_children else None


# [L3] Expression being cast (`x as T` operand or `<T>x` expression)
def _cast_operand(cast: TreeSitterNode) -> TreeSitterNode | None:
    kids = cast.named_children
    if cast.type == "as_expression":
        return kids[0] if kids else None
    return kids[1] if len(kids) >= 2 else None


# [L3] Target type of a cast node (`as T` or `<T>`)
def _cast_target(cast: TreeSitterNode) -> TreeSitterNode | None:
    kids = cast.named_children
    if cast.type == "as_expression":
        return kids[1] if len(kids) >= 2 else None
    args = kids[0] if kids else None
    if args is None or args.type != "type_arguments" or not args.named_children:
        return None
    return args.named_children[0]


BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    PlainBlockRule(TUPLE_SPEC, check_tuple_width),
    PlainBlockRule(DEPTH_SPEC, check_generic_depth),
    BlockRule(LAUNDER_SPEC, check_type_laundering),
)
