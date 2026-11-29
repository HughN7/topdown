"""LLM-02/panic-unwrap for Swift: `try!` and force-unwrap `!` outside tests."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    block_functions,
    iter_nodes,
    line_of,
    text_of,
    violation_at,
)
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

SWIFT_TRY_NODE = "try_expression"
SWIFT_TRY_OPERATOR = "try_operator"
SWIFT_FORCE_TRY = "try!"
SWIFT_POSTFIX_NODE = "postfix_expression"
SWIFT_BANG_NODE = "bang"
SWIFT_LITERAL_NODES = frozenset(
    {"line_string_literal", "integer_literal", "real_literal", "boolean_literal"}
)
SWIFT_INTERPOLATION_NODE = "interpolated_expression"
SWIFT_CALL_NODE = "call_expression"
SWIFT_ARGUMENT_NODE = "value_argument"
SWIFT_FORCE_MESSAGE = (
    "Avoid try! and force-unwrap ! in non-test code -> use do/catch, guard let, "
    "or ?? with a stated default."
)
FORCE_SPEC = RuleSpec("LLM-02", "panic-unwrap")


# [L0] Swift `try!` And Force-Unwrap `!` Sites Outside Tests; Literal-Only Calls Are Exempt
def swift_force_unwraps(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if block.spec.name != "swift" or is_test_path(block.file_path, config):
        return NO_OUTCOME
    test_lines = _test_lines(block)
    sites = [node for node in iter_nodes(block.root_node) if _is_force_site(block, node)]
    found = tuple(
        violation_at(
            block, line_of(node), FORCE_SPEC, message=SWIFT_FORCE_MESSAGE, confidence="structural"
        )
        for node in sites
        if line_of(node) not in test_lines
    )
    return RuleOutcome(found, frozenset())


# [L1] Whether A Node Is A `try!` Expression Or A Force-Unwrap Of A Non-Static Operand
def _is_force_site(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type == SWIFT_TRY_NODE:
        operator = next((part for part in node.children if part.type == SWIFT_TRY_OPERATOR), None)
        return operator is not None and text_of(block, operator) == SWIFT_FORCE_TRY
    if node.type != SWIFT_POSTFIX_NODE or not node.children:
        return False
    if node.children[-1].type != SWIFT_BANG_NODE:
        return False
    return not _is_literal_call(node.named_children[0])


# [L2] Whether A Node Is A Call With At Least One Argument And Only Literal Arguments
def _is_literal_call(node: TreeSitterNode) -> bool:
    if node.type != SWIFT_CALL_NODE:
        return False
    arguments = [part for part in iter_nodes(node) if part.type == SWIFT_ARGUMENT_NODE]
    values = [arg.named_children[-1] for arg in arguments if arg.named_children]
    return (
        bool(arguments)
        and len(values) == len(arguments)
        and all(_is_static_literal(value) for value in values)
    )


# [L3] Whether A Node Is A Literal Without String Interpolation
def _is_static_literal(node: TreeSitterNode) -> bool:
    if node.type not in SWIFT_LITERAL_NODES:
        return False
    return not any(part.type == SWIFT_INTERPOLATION_NODE for part in node.children)


# [L2] Lines Inside Swift Test Items
def _test_lines(block: ParsedBlock) -> frozenset[int]:
    spans = [
        range(entry.start_line, entry.end_line + 1)
        for entry in block_functions(block)
        if is_test_item(block, entry)
    ]
    return frozenset().union(*spans)
