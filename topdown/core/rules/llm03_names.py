"""LLM-03: vague names and single-character names across parameters and locals."""

from __future__ import annotations

import re

from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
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
TYPE_WORD = re.compile(r"[\s:&*?!]*(?:mut\s+)?(\w+)[\s?!]*")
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
            and (_named_after_type(node, name) or vague_scope_exempt(block, prefix, node))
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


# [L2] Vague Binding Named After Its Declared Type (`data: Data`), Own Or Grandparent Declaration
def _named_after_type(node: TreeSitterNode, name: str) -> bool:
    parent = node.parent
    grandparent = parent.parent if parent is not None else None
    texts = (_declared_type(parent), _declared_type(grandparent))
    return any(_type_word(text) == name for text in texts)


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


# [L3] Declared Type Text On An Owner: Its `type` Field, Else A Swift `type_annotation` Child
def _declared_type(owner: TreeSitterNode | None) -> str | None:
    if owner is None:
        return None
    declared = owner.child_by_field_name("type")
    if declared is None:
        declared = next(
            (child for child in owner.named_children if child.type == "type_annotation"), None
        )
    return None if declared is None else (declared.text or b"").decode("utf-8", errors="replace")


# [L3] Lower-Cased Single Type Word Of A Declared Type Text (None When Absent Or Compound)
def _type_word(text: str | None) -> str | None:
    match = None if text is None else TYPE_WORD.fullmatch(text.strip())
    return None if match is None else match.group(1).lower()


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(VAGUE_SPEC, check_vague_names),
    PlainBlockRule(SINGLE_SPEC, check_single_char_names),
)
