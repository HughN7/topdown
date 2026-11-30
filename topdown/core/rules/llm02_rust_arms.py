"""LLM-02 Rust shapes: `Err(_) => <default>` match arms and empty `if let Err(_) = .. {}`."""

from __future__ import annotations

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import iter_nodes, text_of
from topdown.core.ts_node import TreeSitterNode

RUST_ERR_CONSTRUCTOR = "Err"
RUST_DEFAULT_CALL_NAMES = frozenset({"new", "default"})
RUST_DEFAULT_LITERALS = frozenset(
    {
        "string_literal",
        "raw_string_literal",
        "integer_literal",
        "float_literal",
        "boolean_literal",
        "char_literal",
        "unit_expression",
    }
)
RUST_EMPTY_MACROS = frozenset({"vec"})
RUST_NONE_NAME = "None"
RUST_ARM_NODE = "match_arm"
RUST_MATCH_PATTERN = "match_pattern"
RUST_TUPLE_PATTERN = "tuple_struct_pattern"
RUST_WILDCARD_NODES = frozenset({"_", "remaining_field_pattern"})
RUST_PUNCTUATION = frozenset({"(", ")", ","})


# [L0] Match arms `Err(_) => <default value>`
def rust_default_err_arms(block: ParsedBlock) -> list[TreeSitterNode]:
    arms: list[TreeSitterNode] = []
    for node in iter_nodes(block.root_node):
        if node.type != RUST_ARM_NODE:
            continue
        pattern = node.child_by_field_name("pattern")
        value = node.child_by_field_name("value")
        if pattern is None or value is None:
            continue
        if is_wildcard_err_pattern(block, pattern) and _is_default_value(block, value):
            arms.append(node)
    return arms


# [L2] Whether An Arm Value Is a literal, `None`, `X::new()` / `X::default()`, or `vec![]`
def _is_default_value(block: ParsedBlock, value: TreeSitterNode) -> bool:
    if value.type in RUST_DEFAULT_LITERALS:
        return True
    if value.type == "identifier":
        return text_of(block, value) == RUST_NONE_NAME
    if value.type == "call_expression":
        return _is_default_call(block, value)
    if value.type == "macro_invocation":
        return _is_empty_macro(block, value)
    return False


# [L3] Whether A Call Has no arguments and a callee whose last `::` segment is new/default
def _is_default_call(block: ParsedBlock, call: TreeSitterNode) -> bool:
    arguments = call.child_by_field_name("arguments")
    callee = call.child_by_field_name("function")
    if callee is None or arguments is None or arguments.named_children:
        return False
    return text_of(block, callee).rsplit("::", 1)[-1] in RUST_DEFAULT_CALL_NAMES


# [L3] Whether A Macro Invocation Is `vec![]` with an empty token tree
def _is_empty_macro(block: ParsedBlock, macro: TreeSitterNode) -> bool:
    name = macro.child_by_field_name("macro")
    tree = next((kid for kid in macro.named_children if kid.type == "token_tree"), None)
    if name is None or tree is None:
        return False
    return text_of(block, name) in RUST_EMPTY_MACROS and not tree.named_children


# [L0] `if let Err(_) = .. {}` with an empty body and no else branch
def rust_empty_err_if_lets(block: ParsedBlock) -> list[TreeSitterNode]:
    return [
        node
        for node in iter_nodes(block.root_node)
        if node.type == "if_expression" and _is_empty_err_if_let(block, node)
    ]


# [L1] Whether An `if` Is a `let Err(_)` condition, an empty consequence and no alternative
def _is_empty_err_if_let(block: ParsedBlock, node: TreeSitterNode) -> bool:
    condition = node.child_by_field_name("condition")
    consequence = node.child_by_field_name("consequence")
    if condition is None or consequence is None or condition.type != "let_condition":
        return False
    if node.child_by_field_name("alternative") is not None or consequence.named_children:
        return False
    pattern = condition.child_by_field_name("pattern")
    return pattern is not None and is_wildcard_err_pattern(block, pattern)


# [L2] Whether A Pattern Is `Err(_)`, `Err(..)` Or `Err(_name)`: the error is never read
def is_wildcard_err_pattern(block: ParsedBlock, pattern: TreeSitterNode) -> bool:
    node = pattern
    if node.type == RUST_MATCH_PATTERN and node.named_children:
        node = node.named_children[0]
    if node.type != RUST_TUPLE_PATTERN:
        return False
    parts = [kid for kid in node.children if kid.type not in RUST_PUNCTUATION]
    if (
        not parts
        or parts[0].type != "identifier"
        or text_of(block, parts[0]) != RUST_ERR_CONSTRUCTOR
    ):
        return False
    return all(_is_ignored_binding(block, kid) for kid in parts[1:])


# [L3] Whether A Pattern Part Binds nothing usable: `_`, `..` or an identifier starting with `_`
def _is_ignored_binding(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type in RUST_WILDCARD_NODES:
        return True
    return node.type == "identifier" and text_of(block, node).startswith("_")
