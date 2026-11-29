"""Per-language extraction of parameter and local-binding identifier nodes (LLM-03 input)."""

from __future__ import annotations

from collections.abc import Callable

from topdown.core.models import ParsedBlock
from topdown.core.roles.loop_bindings import (
    closure_of_params,
    is_continuation_closure,
    is_indexed_loop_element,
    is_iterator_closure,
    is_loop_head,
    is_loop_let_condition,
    loop_target,
)
from topdown.core.rules.canon03_walk import iter_nodes
from topdown.core.rules.llm03_zig import zig_bindings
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
ALIAS_OWNERS = frozenset({"with_item", "except_clause"})
TYPE_PARAM_CALLS = frozenset({"TypeVar", "ParamSpec", "TypeVarTuple"})
# Node kinds a module or class body can declare (signature parameter lists are deliberately absent)
MODULE_KINDS: dict[str, frozenset[str]] = {
    "python": frozenset(
        {
            "assignment",
            "augmented_assignment",
            "for_statement",
            "for_in_clause",
            "named_expression",
            "as_pattern_target",
            "lambda_parameters",
        }
    ),
    "typescript": frozenset({"variable_declarator", "for_in_statement", "catch_clause"}),
    "tsx": frozenset({"variable_declarator", "for_in_statement", "catch_clause"}),
    "javascript": frozenset({"variable_declarator", "for_in_statement", "catch_clause"}),
    "rust": frozenset({"const_item", "static_item"}),
    "swift": frozenset({"property_declaration", "lambda_parameter"}),
    "go": frozenset({"var_spec"}),
    "c": frozenset({"declaration"}),
    "zig": frozenset({"variable_declaration"}),
}
C_DECLARATORS = frozenset(
    {
        "init_declarator",
        "pointer_declarator",
        "array_declarator",
        "parenthesized_declarator",
        "function_declarator",
    }
)


# [L0] Identifier Bindings (param and local) Declared Anywhere Inside One Function Node
def collect_bindings(block: ParsedBlock, function_node: TreeSitterNode) -> list[Binding]:
    collector = COLLECTORS.get(block.spec.name)
    if collector is None:
        return []
    bindings: list[Binding] = []
    for node in iter_nodes(function_node):
        bindings.extend(_node_bindings(block.spec.name, collector, node))
    return bindings


# [L0] Bindings Of Module Or Class Body Declaration Kinds (signature lists excluded)
def collect_module_bindings(block: ParsedBlock) -> list[Binding]:
    collector = COLLECTORS.get(block.spec.name)
    kinds = MODULE_KINDS.get(block.spec.name, frozenset())
    if collector is None:
        return []
    bindings: list[Binding] = []
    for node in iter_nodes(block.root_node):
        if node.type in kinds:
            bindings.extend(_node_bindings(block.spec.name, collector, node))
    return bindings


# [L1] One Node's Bindings: A Loop Head's Target Is Loop-Scoped, Anything Else Goes To Collector
def _node_bindings(language: str, collector: Collector, node: TreeSitterNode) -> list[Binding]:
    if is_loop_head(language, node):
        return _flag(_loop_leaves(language, node), exempt=True)
    return collector(node)


# [L2] Identifier Leaves A Loop Head Binds; TS/JS for-in/of targets are plain names (no destructure)
def _loop_leaves(language: str, node: TreeSitterNode) -> list[TreeSitterNode]:
    target = loop_target(language, node)
    if language in JS_FAMILY:
        return _js_plain_identifier(target)
    return _pattern_idents(target)


# [L0] Callback Parameters Of TS/JS Arrow Or Function Expressions Anywhere In The Block
def collect_callback_bindings(block: ParsedBlock) -> list[Binding]:
    if block.spec.name not in JS_FAMILY:
        return []
    bindings: list[Binding] = []
    for node in iter_nodes(block.root_node):
        if _is_callback_node(node):
            bindings.extend(_js_bindings(node))
    return bindings


# [L1] Python Parameters (def and lambda), Assignment Targets, And Alias Targets (loop heads: role)
def _python_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind in {"parameters", "lambda_parameters"}:
        exempt = is_iterator_closure(closure_of_params(node))
        leaves: list[TreeSitterNode] = []
        for child in node.named_children:
            leaves.extend(_python_param(child))
        return _flag(leaves, exempt=exempt)
    if kind in {"assignment", "augmented_assignment"}:
        if _is_type_param_declaration(node):
            return []
        return _flag(_pattern_idents(node.child_by_field_name("left")))
    if kind == "named_expression":
        return _flag(_pattern_idents(node.child_by_field_name("name")))
    if kind == "as_pattern_target":
        return _python_with_alias(node)
    return []


# [L1] TS/JS Parameters (closure params exempt when iterator-fed), Catch Params, Plain Declarators
def _js_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind == "formal_parameters":
        exempt = is_iterator_closure(closure_of_params(node))
        leaves: list[TreeSitterNode] = []
        for child in node.named_children:
            leaves.extend(_js_param(child))
        return _flag(leaves, exempt=exempt)
    if kind == "arrow_function":
        leaves = _pattern_idents(node.child_by_field_name("parameter"))
        return _flag(leaves, exempt=is_iterator_closure(node))
    if kind == "catch_clause":
        return _flag(_pattern_idents(node.child_by_field_name("parameter")))
    if kind == "variable_declarator":
        leaves = _js_plain_identifier(node.child_by_field_name("name"))
        return _flag(leaves, exempt=is_indexed_loop_element(node))
    return []


# [L1] Rust Parameters, Let/Const/Static Bindings, Closure Params, Match/Let Patterns
def _rust_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind in {"parameter", "let_declaration"}:
        return _flag(_pattern_idents(node.child_by_field_name("pattern")))
    if kind in {"const_item", "static_item"}:
        return _flag(_pattern_idents(node.child_by_field_name("name")))
    if kind == "closure_parameters":
        exempt = is_iterator_closure(closure_of_params(node))
        leaves: list[TreeSitterNode] = []
        for child in node.named_children:
            leaves.extend(_pattern_idents(child))
        return _flag(leaves, exempt=exempt)
    if kind == "match_arm":
        return _flag(_pattern_idents(_rust_arm_pattern(node)))
    if kind == "let_condition":
        exempt = is_loop_let_condition(node)
        return _flag(_pattern_idents(node.child_by_field_name("pattern")), exempt=exempt)
    return []


# [L1] Swift Parameters (internal name), Closure Parameters, Local Properties (loop heads: role)
def _swift_bindings(node: TreeSitterNode) -> list[Binding]:
    if node.type == "parameter":
        names = [child for child in node.named_children if child.type == "simple_identifier"]
        return _flag(names[-1:])
    if node.type == "lambda_parameter":
        closure = closure_of_params(node)
        exempt = is_iterator_closure(closure) or is_continuation_closure(closure)
        return _flag(_pattern_idents(node.child_by_field_name("name")), exempt=exempt)
    if node.type == "property_declaration":
        return _flag(_pattern_idents(node.child_by_field_name("name")))
    return []


# [L1] Go Parameters (method receivers included), Short Declarations, And Vars (range: role)
def _go_bindings(node: TreeSitterNode) -> list[Binding]:
    kind = node.type
    if kind in {"parameter_declaration", "variadic_parameter_declaration"}:
        return _flag([child for child in node.named_children if child.type == "identifier"])
    if kind == "short_var_declaration":
        return _flag(_pattern_idents(node.child_by_field_name("left")))
    if kind == "var_spec":
        return _flag([child for child in node.named_children if child.type == "identifier"])
    return []


# [L1] C Parameters And Declared Locals/Globals (`int a, *b = 0;`, `int (*callback)(int)`)
def _c_bindings(node: TreeSitterNode) -> list[Binding]:
    if node.type not in {"parameter_declaration", "declaration"}:
        return []
    named = node.named_children
    leaves = [
        _c_declared_name(child) for child in named if child.type in C_DECLARATORS | LEAF_TYPES
    ]
    return _flag([leaf for leaf in leaves if leaf is not None])


# [L2] Identifier A C Declarator Chain Declares; Function Prototypes Declare No Variable
def _c_declared_name(node: TreeSitterNode) -> TreeSitterNode | None:
    current: TreeSitterNode | None = node
    while current is not None and current.type in C_DECLARATORS:
        current = _c_inner_declarator(current)
    return current if current is not None and current.type == "identifier" else None


# [L3] Next Declarator Down A C Chain: Through `(*name)`, And Past A Prototype Never
def _c_inner_declarator(node: TreeSitterNode) -> TreeSitterNode | None:
    inner = node.child_by_field_name("declarator")
    if inner is not None and inner.type == "parenthesized_declarator":
        return next(iter(inner.named_children), None)
    return None if node.type == "function_declarator" else inner


# [L2] Identifier Naming One Python Parameter Child
def _python_param(child: TreeSitterNode) -> list[TreeSitterNode]:
    if child.type in {"default_parameter", "typed_default_parameter"}:
        return _pattern_idents(child.child_by_field_name("name"))
    if child.type == "typed_parameter":
        return _pattern_idents(child.named_children[0] if child.named_children else None)
    return _pattern_idents(child)


# [L2] `with ... as name` or `except ... as name` alias (the bound name of either form)
def _python_with_alias(node: TreeSitterNode) -> list[Binding]:
    owner = node.parent.parent if node.parent is not None else None
    if owner is None or owner.type not in ALIAS_OWNERS:
        return []
    return _flag(_pattern_idents(node.named_children[0] if node.named_children else None))


# [L2] Whether one Python assignment declares a generic type parameter (`T = TypeVar("T")`)
def _is_type_param_declaration(node: TreeSitterNode) -> bool:
    right = node.child_by_field_name("right")
    if node.type != "assignment" or right is None or right.type != "call":
        return False
    callee = right.child_by_field_name("function")
    text = (callee.text or b"").decode("utf-8", errors="replace") if callee is not None else ""
    return text.rsplit(".", 1)[-1] in TYPE_PARAM_CALLS


# [L2] Identifier Leaves Of One TS/JS Formal Parameter
def _js_param(child: TreeSitterNode) -> list[TreeSitterNode]:
    if child.type in {"required_parameter", "optional_parameter"}:
        return _pattern_idents(child.child_by_field_name("pattern"))
    return _pattern_idents(child)


# [L3] The Node Itself When It Is A Plain Identifier (TS/JS destructuring patterns excluded)
def _js_plain_identifier(name: TreeSitterNode | None) -> list[TreeSitterNode]:
    return [name] if name is not None and name.type == "identifier" else []


# [L2] Pattern Of One Rust Match Arm (first child of its `match_pattern` wrapper; guards excluded)
def _rust_arm_pattern(arm: TreeSitterNode) -> TreeSitterNode | None:
    pattern = arm.child_by_field_name("pattern")
    if pattern is None or pattern.type != "match_pattern":
        return pattern
    return pattern.named_children[0] if pattern.named_children else None


# [L3] Identifier Leaves Bound By A Destructuring Or Plain Pattern, Walked Depth-First With A Stack
def _pattern_idents(node: TreeSitterNode | None) -> list[TreeSitterNode]:
    leaves: list[TreeSitterNode] = []
    pending: list[TreeSitterNode | None] = [node]
    while pending:
        current = pending.pop()
        if current is None:
            continue
        if current.type in LEAF_TYPES:
            leaves.append(current)
        elif current.type in WRAPPED_FIELD:
            pending.append(current.child_by_field_name(WRAPPED_FIELD[current.type]))
        elif current.type == "tuple_struct_pattern":
            # Rust `Some(n)`: the constructor path (first named child) is not a binding
            pending.extend(reversed(current.named_children[1:]))
        elif current.type in PASS_THROUGH:
            pending.extend(reversed(current.named_children))
    return leaves


# [L3] Mark Pattern Leaves With The Loop-Target Vague-Name Exemption Flag
def _flag(leaves: list[TreeSitterNode], *, exempt: bool = False) -> list[Binding]:
    return [(leaf, exempt) for leaf in leaves]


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
    "c": _c_bindings,
    "zig": zig_bindings,
}
