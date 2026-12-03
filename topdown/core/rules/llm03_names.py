"""LLM-03: vague names and single-character names across parameters and locals."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.binding_scope import declared_text, is_indirect_binding, type_word
from topdown.core.roles.byte_buffers import BYTE_BUFFER_NOUNS, is_byte_buffer_type
from topdown.core.roles.loop_index_names import is_loop_index_name
from topdown.core.roles.math_names import MATH_NAMES, is_math_scope
from topdown.core.rules.canon03_walk import block_functions, line_of, text_of, violation_at
from topdown.core.rules.llm03_bindings import (
    collect_bindings,
    collect_callback_bindings,
    collect_module_bindings,
)
from topdown.core.rules.llm03_callbacks import is_callback_context
from topdown.core.rules.llm03_scope import code_line_prefix, vague_scope_exempt
from topdown.core.rules.llm03_values import declared_names_binding, value_names_binding
from topdown.core.rules.rule_types import BlockRule, PlainBlockRule
from topdown.core.testing_scope import is_test_item
from topdown.core.ts_node import TreeSitterNode

VAGUE_NOUNS = frozenset({"data", "info", "item", "temp", "result", "handler"})
EXEMPT_NAMES = frozenset({"_", "self", "cls", "this"})
VAGUE_SPEC = RuleSpec("LLM-03", "vague-name")
SINGLE_SPEC = RuleSpec("LLM-03", "single-char")


# [L0] LLM-03/vague-name For data/info/item/temp/result/handler Bindings
def check_vague_names(block: ParsedBlock) -> RuleOutcome:
    return RuleOutcome(_scan(block, "vague-name"), frozenset())


# [L0] LLM-03/single-char For One-Letter Parameter And Local Names; allow_loop_index_names lets
# i/j/k declared in a loop header pass
def check_single_char_names(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    allow_loop = config.thresholds.allow_loop_index_names
    return RuleOutcome(_scan(block, "single-char", allow_loop=allow_loop), frozenset())


# [L1] Violations Of One Category Across The Block (module-scope entries first)
def _scan(block: ParsedBlock, category: str, *, allow_loop: bool = False) -> tuple[Violation, ...]:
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
            and (_bound_by_role(block, node, name) or vague_scope_exempt(block, prefix, node))
        )
        math = name in MATH_NAMES and is_math_scope(block.spec.name, node)
        if allow_loop and is_loop_index_name(block.spec.name, name, node):
            continue
        if _category_of(name, exempt, math) == category:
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


# [L2] Vague Binding Its Own Type, Value Or Role Names (S9); Else It Needs The Scope Gate
def _bound_by_role(block: ParsedBlock, node: TreeSitterNode, name: str) -> bool:
    declared = declared_text(node)
    if type_word(declared) == name or declared_names_binding(block, declared, name):
        return True
    if name in BYTE_BUFFER_NOUNS and is_byte_buffer_type(
        declared, indirect=is_indirect_binding(node)
    ):
        return True
    return is_callback_context(block, node, declared) or value_names_binding(block, node, name)


# [L3] Category Of One Name Given Its Vague-Name And Math-Scope Exemptions (None: not flagged).
# Only the coordinate names x/y/z/w/u/v are math-exempt; loop indexes stay flagged
def _category_of(name: str, exempt_vague: bool, math_exempt: bool) -> str | None:
    if name in EXEMPT_NAMES:
        return None
    if len(name) == 1:
        return None if math_exempt else "single-char"
    return "vague-name" if name in VAGUE_NOUNS and not exempt_vague else None


# [L3] Build The Category-Specific LLM-03 Violation
def _violation(block: ParsedBlock, line: int, *, name: str, category: str) -> Violation:
    label = "Vague" if category == "vague-name" else "Single-char"
    spec = VAGUE_SPEC if category == "vague-name" else SINGLE_SPEC
    message = f"{label} name '{name}' -> use a descriptive domain noun."
    return violation_at(block, line, spec, message=message)


BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    PlainBlockRule(VAGUE_SPEC, check_vague_names),
    BlockRule(SINGLE_SPEC, check_single_char_names),
)
