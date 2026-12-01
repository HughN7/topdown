"""LLM-06/dead-param: a named parameter that its function body never reads (warn).

Exempt, because the signature is not the author's to shrink: `_`-prefixed names, receivers
(`self`/`cls`/`this`), constructor parameter properties (`public`/`private`/`readonly`
parameters declare a field), imposed signatures (trait and protocol impls, overrides, callback
references, function-table members, Swift callback-family parameters that three or more siblings
declare identically), methods of a class that names a base, attributed functions, and stub
bodies. Discards, bare statements, `del`, and member names are not reads (roles/param_reads.py).
"""

from __future__ import annotations

from topdown.core.models import FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.callback_families import shares_family_parameter
from topdown.core.roles.callbacks import NAME_NODES
from topdown.core.roles.imposed_contracts import nearest_ancestor
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.roles.param_reads import (
    READ_GRAMMARS,
    ReadGrammar,
    inline_format_names,
    is_non_read,
    is_stub_body,
)
from topdown.core.rules.canon03_arity import parameter_names
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    block_functions,
    iter_nodes,
    text_of,
    violation_at,
)
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

SPEC = RuleSpec("LLM-06", "dead-param")
RECEIVER_NAMES = frozenset({"self", "cls", "this"})
CONSTRUCTOR_NAME = "constructor"
FIELD_MODIFIERS = frozenset({"accessibility_modifier", "override_modifier", "readonly"})
MESSAGE = (
    "Parameter '{name}' of '{fn}' is never read -> delete it "
    "(or prefix with _ when a signature forces it)."
)


# [L0] Dead-Parameter Findings For Every Function Whose Named Parameters Its Body Never Reads
def check_dead_params(block: ParsedBlock) -> RuleOutcome:
    grammar = READ_GRAMMARS.get(block.spec.name)
    if grammar is None:
        return NO_OUTCOME
    found: list[Violation] = []
    for entry in block_functions(block):
        found.extend(_dead_in(block, entry, grammar))
    return RuleOutcome(tuple(found), frozenset())


# [L1] Findings For One Function's Unread, Checked Parameters; An Exempt Function Yields Nothing
def _dead_in(block: ParsedBlock, entry: FunctionEntry, grammar: ReadGrammar) -> list[Violation]:
    fn_node = entry.node
    imposition = imposition_of(block, fn_node)
    if imposition is not Imposition.NONE or _is_shape_exempt(block, fn_node, grammar):
        return []
    body = fn_node.child_by_field_name("body")
    if body is None or is_stub_body(block, body, grammar):
        return []
    inline_reads = inline_format_names(block, body, grammar)
    field_names = _field_parameter_names(block, entry)
    return [
        violation_at(
            block,
            line,
            SPEC,
            message=MESSAGE.format(name=name, fn=entry.name),
            confidence="structural",
        )
        for index, (name, line) in enumerate(parameter_names(block, fn_node))
        if _is_checked(name, index)
        and name not in field_names
        and name not in inline_reads
        and not _is_read(block, body, name, grammar)
        and not shares_family_parameter(block, fn_node, name)
    ]


# [L2] Whether The Function Is Exempt By Its Shape: Wrapped Or Attributed, Or A Method Of A Class
# That Names A Base (a decorator, attribute, base class or interface fixes the signature)
def _is_shape_exempt(block: ParsedBlock, fn_node: TreeSitterNode, grammar: ReadGrammar) -> bool:
    wrapper = fn_node.parent
    wrapped = wrapper is not None and wrapper.type in grammar.wrapper_types
    cls = nearest_ancestor(fn_node, grammar.class_types)
    in_heritage_class = cls is not None and any(
        kid.type in grammar.heritage_types for kid in cls.named_children
    )
    return (
        wrapped
        or in_heritage_class
        or _attribute_above(block, fn_node, grammar)
        or _has_modifier_attribute(fn_node, grammar)
    )


# [L3] Whether A Parameter Is Checked: Not `_`-Prefixed, And Not The Receiver Of A Method
def _is_checked(name: str, index: int) -> bool:
    if name.startswith("_"):
        return False
    return not (index == 0 and name in RECEIVER_NAMES)


# [L2] Names Of A Constructor's Parameter Properties (Each Declares A Class Field)
def _field_parameter_names(block: ParsedBlock, entry: FunctionEntry) -> frozenset[str]:
    if entry.name != CONSTRUCTOR_NAME:
        return frozenset()
    params = entry.node.child_by_field_name("parameters")
    if params is None:
        return frozenset()
    names: set[str] = set()
    for param in params.named_children:
        pattern = param.child_by_field_name("pattern")
        # `readonly` is an anonymous keyword child, so scan every child, not only the named ones
        has_modifier = any(kid.type in FIELD_MODIFIERS for kid in param.children)
        if pattern is not None and has_modifier:
            names.add(text_of(block, pattern))
    return frozenset(names)


# [L3] Whether The Nearest Non-Comment Sibling Above The Function Is An Attribute Node
def _attribute_above(block: ParsedBlock, fn_node: TreeSitterNode, grammar: ReadGrammar) -> bool:
    parent = fn_node.parent
    if parent is None or not grammar.attribute_siblings:
        return False
    previous: TreeSitterNode | None = None
    for kid in parent.named_children:
        if kid.start_byte == fn_node.start_byte and kid.end_byte == fn_node.end_byte:
            break
        if kid.type not in block.spec.comment_nodes:
            previous = kid
    return previous is not None and previous.type in grammar.attribute_siblings


# [L3] Whether A Swift Function Lists An Attribute (`@objc`) Among Its Modifiers
def _has_modifier_attribute(fn_node: TreeSitterNode, grammar: ReadGrammar) -> bool:
    if grammar.modifier_attribute is None:
        return False
    holder_type, attribute_type = grammar.modifier_attribute
    for kid in fn_node.named_children:
        if kid.type != holder_type:
            continue
        if any(item.type == attribute_type for item in kid.named_children):
            return True
    return False


# [L3] Whether The Body Reads The Name: An Identifier Outside Discards, Bare Statements, Members
def _is_read(block: ParsedBlock, body: TreeSitterNode, name: str, grammar: ReadGrammar) -> bool:
    return any(
        node.type in NAME_NODES
        and text_of(block, node) == name
        and not is_non_read(block, node, grammar)
        for node in iter_nodes(body)
    )


BLOCK_RULES: tuple[PlainBlockRule, ...] = (PlainBlockRule(SPEC, check_dead_params),)
