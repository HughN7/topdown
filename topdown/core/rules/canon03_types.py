"""CANON-03 type rules: tuple-width, generic-depth, and chained type-laundering casts."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, TypeComplexity, Violation
from topdown.core.roles.type_laundering import (
    FEATURE_PROBE_EQUALITY_OPERATOR,
    FEATURE_PROBE_LITERALS,
    FEATURE_PROBE_PASS_THROUGH,
    FEATURE_PROBE_TYPEOF_OPERATOR,
    GLOBAL_CHAIN_OPERANDS,
    IDENTITY_COMPARISON_OPERATORS,
    PLATFORM_GLOBAL_ROOTS,
    TYPE_GUARD_RETURN_NODES,
    TYPE_PARAMETER_NAME_FIELD,
    TYPE_PARAMETER_NODE,
    TYPE_PARAMETERS_FIELD,
)
from topdown.core.rules.canon03_measure import collect_type_nodes, measure_type
from topdown.core.rules.canon03_walk import (
    FUNCTION_LIKE,
    Confidence,
    block_functions,
    code_children,
    iter_nodes,
    line_of,
    text_of,
    violation_at,
)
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


# [L0] CANON-03/type-laundering For `x as unknown as T` And `<T><any>x` Chains (TS/TSX, Not Tests
# Or Exempt Shapes: Type Guards, Identity Operands, Feature Probes)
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
        if not _is_exempt_launder(block, node):
            found.append(
                violation_at(
                    block,
                    line_of(node),
                    LAUNDER_SPEC,
                    message=LAUNDER_MESSAGE,
                    confidence=_launder_confidence(block, node),
                )
            )
    return RuleOutcome(tuple(found), frozenset())


# [L1] (line, measured complexity) For Every Annotation Root Inside The Block's Functions
def _measured_types(block: ParsedBlock) -> list[tuple[int, TypeComplexity]]:
    roots: dict[int, TreeSitterNode] = {}
    for entry in block_functions(block):
        for type_node in collect_type_nodes(entry.node, block.spec):
            roots[type_node.start_byte] = type_node
    return [
        (line_of(root), measure_type(root, block.source_bytes, block.spec))
        for root in roots.values()
    ]


# [L1] Review-Candidate When The Cast Targets A Type Parameter Of An Enclosing Function Or Class
def _launder_confidence(block: ParsedBlock, cast: TreeSitterNode) -> Confidence:
    target = _cast_target(cast)
    if target is None or target.type != "type_identifier":
        return "structural"
    names = _enclosing_type_parameters(block, cast)
    return "review-candidate" if text_of(block, target) in names else "structural"


# [L2] Names Declared As Type Parameters By The Ancestors Of A Node (Functions, Methods, Classes)
def _enclosing_type_parameters(block: ParsedBlock, node: TreeSitterNode) -> set[str]:
    names: set[str] = set()
    current = node.parent
    while current is not None:
        names.update(_declared_type_parameters(block, current))
        current = current.parent
    return names


# [L3] Names Of The Type Parameters One Node Declares Under Its `type_parameters` Field
def _declared_type_parameters(block: ParsedBlock, owner: TreeSitterNode) -> list[str]:
    params = owner.child_by_field_name(TYPE_PARAMETERS_FIELD)
    if params is None:
        return []
    declared = [
        param.child_by_field_name(TYPE_PARAMETER_NAME_FIELD)
        for param in params.named_children
        if param.type == TYPE_PARAMETER_NODE
    ]
    return [text_of(block, name) for name in declared if name is not None]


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


# [L1] Whether A Laundering Cast Is A Runtime Type Test, An Identity Operand, Or A Feature Probe
def _is_exempt_launder(block: ParsedBlock, cast: TreeSitterNode) -> bool:
    # The nearest enclosing function declares a type-predicate return (`x is T`).
    owner = _enclosing_function(cast)
    returns = owner.child_by_field_name("return_type") if owner is not None else None
    inside_type_guard = returns is not None and returns.type in TYPE_GUARD_RETURN_NODES
    return (
        inside_type_guard
        or _is_identity_operand(cast)
        or _is_inline_probe(block, cast)
        or _is_bound_probe(block, cast)
    )


# [L2] Whether The Cast, Through Parentheses, Is An Operand Of `===` Or `!==`
def _is_identity_operand(cast: TreeSitterNode) -> bool:
    holder = _outermost_parentheses(cast).parent
    if holder is None or holder.type != "binary_expression":
        return False
    return any(child.type in IDENTITY_COMPARISON_OPERATORS for child in holder.children)


# [L2] Whether The Cast Sits inside the operand of a `typeof <operand> === 'function'` check
def _is_inline_probe(block: ParsedBlock, cast: TreeSitterNode) -> bool:
    return any(
        operand.start_byte <= cast.start_byte and cast.end_byte <= operand.end_byte
        for operand in _function_probe_operands(block, block.root_node)
    )


# [L2] Whether The Cast's bound name is probed with `typeof <name> === 'function'` right after
def _is_bound_probe(block: ParsedBlock, cast: TreeSitterNode) -> bool:
    declarator = _initialized_declarator(cast)
    if declarator is None:
        return False
    name = declarator.child_by_field_name("name")
    following = _next_statement(block, declarator.parent)
    if name is None or name.type != "identifier" or following is None:
        return False
    bound = text_of(block, name)
    return any(
        operand.type == "identifier" and text_of(block, operand) == bound
        for operand in _function_probe_operands(block, following)
    )


# [L3] Nearest Ancestor That Is A Function-Like Node, Or None
def _enclosing_function(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type not in FUNCTION_LIKE:
        current = current.parent
    return current


# [L3] The Outermost Parenthesized Wrapper Around A Node (The Node Itself When Not Parenthesized)
def _outermost_parentheses(node: TreeSitterNode) -> TreeSitterNode:
    current = node
    while current.parent is not None and current.parent.type == "parenthesized_expression":
        current = current.parent
    return current


# [L3] The variable_declarator This Cast Initializes (Through Pass-Through Wrappers), Or None
def _initialized_declarator(cast: TreeSitterNode) -> TreeSitterNode | None:
    top = cast
    while top.parent is not None and top.parent.type in FEATURE_PROBE_PASS_THROUGH:
        top = top.parent
    holder = top.parent
    if holder is None or holder.type != "variable_declarator":
        return None
    value = holder.child_by_field_name("value")
    if value is None or (value.start_byte, value.end_byte) != (top.start_byte, top.end_byte):
        return None
    return holder


# [L3] The Named Statement After This One In Its Parent (Comments Skipped), Or None
def _next_statement(block: ParsedBlock, statement: TreeSitterNode | None) -> TreeSitterNode | None:
    if statement is None or statement.parent is None:
        return None
    siblings = code_children(block, statement.parent)
    for index, sibling in enumerate(siblings[:-1]):
        if sibling.start_byte == statement.start_byte:
            return siblings[index + 1]
    return None


# [L3] Argument Of Every `typeof <argument> === 'function'` Check In A Subtree (Either Side)
def _function_probe_operands(block: ParsedBlock, root: TreeSitterNode) -> list[TreeSitterNode]:
    operands: list[TreeSitterNode] = []
    for node in iter_nodes(root):
        is_probe_comparison = (
            node.type == "binary_expression"
            and FEATURE_PROBE_EQUALITY_OPERATOR in {child.type for child in node.children}
            and any(
                side.type == "string" and text_of(block, side) in FEATURE_PROBE_LITERALS
                for side in node.named_children
            )
        )
        if is_probe_comparison:
            operands.extend(
                side.named_children[0]
                for side in node.named_children
                if side.type == "unary_expression"
                and side.children[0].type == FEATURE_PROBE_TYPEOF_OPERATOR
                and side.named_children
            )
    return operands


BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    PlainBlockRule(TUPLE_SPEC, check_tuple_width),
    PlainBlockRule(DEPTH_SPEC, check_generic_depth),
    BlockRule(LAUNDER_SPEC, check_type_laundering),
)
