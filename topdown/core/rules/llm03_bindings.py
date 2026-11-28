"""Per-language extraction of parameter and local-binding identifier nodes (LLM-03 input)."""

from __future__ import annotations

from collections.abc import Callable

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import iter_nodes
from topdown.core.ts_node import TreeSitterNode

Binding = tuple[TreeSitterNode, bool]
Collector = Callable[[TreeSitterNode], list[Binding]]
JS_FAMILY = frozenset({"typescript", "tsx", "javascript"})
CALLBACK_OWNERS = frozenset(
    {"arrow_function", "function_expression", "function", "generator_function"}
)
LEAF_TYPES = frozenset({"identifier", "shorthand_property_identifier_pattern", "simple_identifier"})
PASS_THROUGH = frozenset(
    {
        "pattern_list",
        "tuple_pattern",
        "list_pattern",
        "list_splat_pattern",
        "dictionary_splat_pattern",
        "parenthesized_pattern",
        "object_pattern",
        "array_pattern",
        "rest_pattern",
        "expression_list",
        "pattern",
        "reference_pattern",
        "mut_pattern",
        "slice_pattern",
    }
)
WRAPPED_FIELD = {
    "assignment_pattern": "left",
    "object_assignment_pattern": "left",
    "pair_pattern": "value",
}


# [L0] Identifier Bindings (param and local) Declared Anywhere Inside One Function Node
def collect_bindings(block: ParsedBlock, function_node: TreeSitterNode) -> list[Binding]:
    collector = COLLECTORS.get(block.spec.name)
    if collector is None:
        return []
    return [found for node in iter_nodes(function_node) for found in collector(node)]


# [L0] Callback Parameters Of TS/JS Arrow Or Function Expressions Anywhere In The Block
def collect_callback_bindings(block: ParsedBlock) -> list[Binding]:
    if block.spec.name not in JS_FAMILY:
        return []
    return [
        found
        for node in iter_nodes(block.root_node)
        if _is_callback_node(node)
        for found in _js_bindings(node)
    ]


# [L1] Python Parameters, Assignment Targets, Loop Targets, And `with ... as` Aliases
def _python_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind == "parameters":
        return _flag([leaf for child in node.named_children for leaf in _python_param(child)])
    if kind in {"assignment", "augmented_assignment", "for_statement"}:
        return _flag(_pattern_idents(node.child_by_field_name("left")))
    if kind == "for_in_clause":
        return _flag(_pattern_idents(node.child_by_field_name("left")), exempt=True)
    if kind == "named_expression":
        return _flag(_pattern_idents(node.child_by_field_name("name")))
    if kind == "as_pattern_target":
        return _python_with_alias(node)
    return []


# [L1] TS/JS Parameters, Single-Identifier Variable Declarators, And For-In/Of Targets
def _js_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind == "formal_parameters":
        return _flag([leaf for child in node.named_children for leaf in _js_param(child)])
    if kind == "arrow_function":
        return _flag(_pattern_idents(node.child_by_field_name("parameter")))
    if kind == "variable_declarator":
        name = node.child_by_field_name("name")
        return _flag([name] if name is not None and name.type == "identifier" else [])
    if kind == "for_in_statement":
        left = node.child_by_field_name("left")
        return _flag([left] if left is not None and left.type == "identifier" else [])
    return []


# [L1] Rust Parameters, Let Bindings, And For Patterns (self parameters are not bindings)
def _rust_bindings(node: TreeSitterNode) -> list[Binding]:
    if node.type in {"parameter", "let_declaration", "for_expression"}:
        return _flag(_pattern_idents(node.child_by_field_name("pattern")))
    return []


# [L1] Swift Parameters (internal name), Local Properties, And For Items
def _swift_bindings(node: TreeSitterNode) -> list[Binding]:
    if node.type == "parameter":
        names = [child for child in node.named_children if child.type == "simple_identifier"]
        return _flag(names[-1:])
    if node.type == "property_declaration":
        return _flag(_pattern_idents(node.child_by_field_name("name")))
    if node.type == "for_statement":
        return _flag(_pattern_idents(node.child_by_field_name("item")))
    return []


# [L1] Go Parameters (receivers excluded), Short Declarations, Vars, And Range Targets
def _go_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind in {"parameter_declaration", "variadic_parameter_declaration"}:
        names = [child for child in node.named_children if child.type == "identifier"]
        return _flag([] if _is_go_receiver(node) else names)
    if kind in {"short_var_declaration", "range_clause"}:
        return _flag(_pattern_idents(node.child_by_field_name("left")))
    if kind == "var_spec":
        return _flag([child for child in node.named_children if child.type == "identifier"])
    return []


# [L2] Identifier Naming One Python Parameter Child
def _python_param(child: TreeSitterNode) -> list[TreeSitterNode]:
    if child.type in {"default_parameter", "typed_default_parameter"}:
        return _pattern_idents(child.child_by_field_name("name"))
    if child.type == "typed_parameter":
        return _pattern_idents(child.named_children[0] if child.named_children else None)
    return _pattern_idents(child)


# [L2] `with ... as name` alias (except-handler aliases are not bindings of interest)
def _python_with_alias(node: TreeSitterNode) -> list[Binding]:
    owner = node.parent.parent if node.parent is not None else None
    if owner is None or owner.type != "with_item":
        return []
    return _flag(_pattern_idents(node.named_children[0] if node.named_children else None))


# [L2] Identifier Leaves Of One TS/JS Formal Parameter
def _js_param(child: TreeSitterNode) -> list[TreeSitterNode]:
    if child.type in {"required_parameter", "optional_parameter"}:
        return _pattern_idents(child.child_by_field_name("pattern"))
    return _pattern_idents(child)


# [L3] Identifier Leaves Bound By A Destructuring Or Plain Pattern
def _pattern_idents(node: TreeSitterNode | None) -> list[TreeSitterNode]:
    if node is None:
        return []
    if node.type in LEAF_TYPES:
        return [node]
    if node.type in WRAPPED_FIELD:
        return _pattern_idents(node.child_by_field_name(WRAPPED_FIELD[node.type]))
    if node.type not in PASS_THROUGH:
        return []
    return [leaf for child in node.named_children for leaf in _pattern_idents(child)]


# [L3] Mark Pattern Leaves With The Loop-Target Vague-Name Exemption Flag
def _flag(leaves: list[TreeSitterNode], *, exempt: bool = False) -> list[Binding]:
    return [(leaf, exempt) for leaf in leaves]


# [L3] Whether A Go parameter declaration is the method receiver
def _is_go_receiver(node: TreeSitterNode) -> bool:
    parent = node.parent
    owner = parent.parent if parent is not None else None
    if parent is None or owner is None or owner.type != "method_declaration":
        return False
    receiver = owner.child_by_field_name("receiver")
    return receiver is not None and receiver.start_byte == parent.start_byte


# [L3] An arrow function or the formal parameters owned by a function expression
def _is_callback_node(node: TreeSitterNode) -> bool:
    if node.type == "arrow_function":
        return True
    owner = node.parent
    return node.type == "formal_parameters" and owner is not None and owner.type in CALLBACK_OWNERS


COLLECTORS: dict[str, Collector] = {
    "python": _python_bindings,
    "typescript": _js_bindings,
    "tsx": _js_bindings,
    "javascript": _js_bindings,
    "rust": _rust_bindings,
    "swift": _swift_bindings,
    "go": _go_bindings,
}
