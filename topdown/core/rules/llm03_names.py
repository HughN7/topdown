"""LLM-03: vague names and single-character names across parameters and locals."""

from __future__ import annotations

import re

from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.binding_scope import bound_values, node_text
from topdown.core.roles.byte_buffers import BYTE_BUFFER_NOUNS, is_byte_buffer_type
from topdown.core.roles.loop_bindings import CALL_NODES, callee_node
from topdown.core.rules.canon03_walk import block_functions, line_of, text_of, violation_at
from topdown.core.rules.llm03_bindings import (
    collect_bindings,
    collect_callback_bindings,
    collect_module_bindings,
)
from topdown.core.rules.llm03_scope import code_line_prefix, vague_scope_exempt
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.testing_scope import is_test_item
from topdown.core.ts_node import TreeSitterNode

VAGUE_NOUNS = frozenset({"data", "info", "item", "temp", "result", "handler"})
EXEMPT_NAMES = frozenset({"_", "self", "cls", "this"})
# A declared type's final identifier: optional `mut`/`const`, an optional qualifier path, the name
TYPE_WORD = re.compile(r"[\s:&*?!]*(?:(?:mut|const)\s+)?(?:\w+(?:\.|::))*(\w+)[\s?!]*")
CAMEL_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+|[0-9]+")
# The noun of `item = cursor.item()`: the bound name is also the accessor method name
ACCESSOR_NAME = "item"
# Node types that build a value of a named type, mapped to the field naming that type (None: callee)
CONSTRUCTED_TYPE_FIELDS: dict[str, str | None] = {
    "call_expression": None,
    "call": None,
    "composite_literal": "type",  # Go `T{...}`
    "new_expression": "constructor",  # TypeScript `new T()`
    "struct_expression": "name",  # Rust `T { ... }`
}
VAGUE_SPEC = RuleSpec("LLM-03", "vague-name")
SINGLE_SPEC = RuleSpec("LLM-03", "single-char")


# [L0] LLM-03/vague-name For data/info/item/temp/result/handler Bindings
def check_vague_names(block: ParsedBlock) -> RuleOutcome:
    return RuleOutcome(_scan(block, "vague-name"), frozenset())


# [L0] LLM-03/single-char For One-Letter Parameter And Local Names
def check_single_char_names(block: ParsedBlock) -> RuleOutcome:
    return RuleOutcome(_scan(block, "single-char"), frozenset())


# [L1] Violations Of One Category Across The Block (module-scope entries first)
def _scan(block: ParsedBlock, category: str) -> tuple[Violation, ...]:
    unique = {
        ident.start_byte: (ident, exempt_vague)
        for ident, exempt_vague in (
            *collect_module_bindings(block),
            *_function_bindings(block),
            *collect_callback_bindings(block),
        )
    }
    prefix = code_line_prefix(block)
    hits: list[Violation] = []
    for node, exempt_vague in unique.values():
        name = text_of(block, node)
        exempt = exempt_vague or (
            name in VAGUE_NOUNS
            and (_bound_by_role(node, name) or vague_scope_exempt(block, prefix, node))
        )
        if _category_of(name, exempt) == category:
            hits.append(_violation(block, line_of(node), name=name, category=category))
    return tuple(hits)


# [L2] (Identifier, Exempt) For Every Function Binding; Test Items Are Exempt From Vague Names
def _function_bindings(block: ParsedBlock) -> list[tuple[TreeSitterNode, bool]]:
    found: list[tuple[TreeSitterNode, bool]] = []
    for entry in block_functions(block):
        in_test = is_test_item(block, entry)
        bindings = collect_bindings(block, entry.node)
        found.extend((ident, exempt or in_test) for ident, exempt in bindings)
    return found


# [L2] Vague Binding Whose Own Type Or Bound Value Names It (S9); Else It Needs The Scope Gate
def _bound_by_role(node: TreeSitterNode, name: str) -> bool:
    declared = _declared_text(node)
    if _type_word(declared) == name:
        return True
    if name in BYTE_BUFFER_NOUNS and is_byte_buffer_type(declared):
        return True
    values = bound_values(node)
    if name == ACCESSOR_NAME and any(_is_accessor_call(value) for value in values):
        return True
    return name in (_type_word(_constructed_type_text(value), constructed=True) for value in values)


# [L3] Declared Type Text Of A Binding: Its `type` Field Or `type_annotation` Child, On Its
# Own Declaration Else On The Declaration Around It
def _declared_text(node: TreeSitterNode) -> str | None:
    parent = node.parent
    grandparent = parent.parent if parent is not None else None
    for owner in (parent, grandparent):
        if owner is None:
            continue
        declared = owner.child_by_field_name("type")
        if declared is None:
            declared = next(
                (child for child in owner.named_children if child.type == "type_annotation"), None
            )
        if declared is not None:
            return node_text(declared)
    return None


# [L3] Lower-Cased Last Camel Word Of A Type's Final Identifier (`http.Handler` -> handler);
# Constructed types must be capitalised (a constructor, not a lower-case method call)
def _type_word(text: str | None, *, constructed: bool = False) -> str | None:
    match = None if text is None else TYPE_WORD.fullmatch(text.strip())
    if match is None or (constructed and not match.group(1)[:1].isupper()):
        return None
    words = CAMEL_WORD.findall(match.group(1))
    return (words[-1] if words else match.group(1)).lower()


# [L3] Whether A Value Is A Method Call On A Receiver Named By ACCESSOR_NAME (`cursor.item()`)
def _is_accessor_call(value: TreeSitterNode) -> bool:
    if value.type not in CALL_NODES:
        return False
    receiver, dot, method = node_text(callee_node(value)).rpartition(".")
    return bool(dot) and bool(receiver) and method == ACCESSOR_NAME


# [L3] Source Text Of The Type A Constructor Call Or Literal Builds ("" when it builds none); a call
# builds a type only through a bare type name (`DropInfo(...)`), never a method (`file.Data()`)
def _constructed_type_text(value: TreeSitterNode) -> str:
    if value.type not in CONSTRUCTED_TYPE_FIELDS:
        return ""
    field = CONSTRUCTED_TYPE_FIELDS[value.type]
    if field is not None:
        return node_text(value.child_by_field_name(field))
    callee = node_text(callee_node(value))
    return "" if "." in callee else callee


# [L3] Category Of One Name Given Its Vague-Name Exemption (None When Not Flagged)
def _category_of(name: str, exempt_vague: bool) -> str | None:
    if name in EXEMPT_NAMES:
        return None
    if len(name) == 1:
        return "single-char"
    return "vague-name" if name in VAGUE_NOUNS and not exempt_vague else None


# [L3] Build The Category-Specific LLM-03 Violation
def _violation(block: ParsedBlock, line: int, *, name: str, category: str) -> Violation:
    label = "Vague" if category == "vague-name" else "Single-char"
    spec = VAGUE_SPEC if category == "vague-name" else SINGLE_SPEC
    message = f"{label} name '{name}' -> use a descriptive domain noun."
    return violation_at(block, line, spec, message=message)


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(VAGUE_SPEC, check_vague_names),
    PlainBlockRule(SINGLE_SPEC, check_single_char_names),
)
