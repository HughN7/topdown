"""LLM-03: vague names and single-character names across parameters and locals."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon03_walk import block_functions, line_of, text_of, violation_at
from topdown.core.rules.llm03_bindings import collect_bindings, collect_callback_bindings
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_item
from topdown.core.ts_node import TreeSitterNode

VAGUE_NOUNS = frozenset({"data", "info", "item", "temp", "result", "handler"})
EXEMPT_NAMES = frozenset({"_", "self", "cls", "this"})
VAGUE_SPEC = RuleSpec("LLM-03", "vague-name")
SINGLE_SPEC = RuleSpec("LLM-03", "single-char")


# [L0] LLM-03/vague-name For data/info/item/temp/result/handler Bindings
def check_vague_names(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(_scan(block, "vague-name"), frozenset())


# [L0] LLM-03/single-char For One-Letter Parameter And Local Names
def check_single_char_names(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(_scan(block, "single-char"), frozenset())


# [L1] Violations Of One Category Across Every Function Of The Block
def _scan(block: ParsedBlock, category: str) -> tuple[Violation, ...]:
    found = _function_bindings(block)
    unique = {
        ident.start_byte: (ident, exempt_vague)
        for ident, exempt_vague in (*found, *collect_callback_bindings(block))
    }
    names = [(line_of(ident), text_of(block, ident), exempt) for ident, exempt in unique.values()]
    return tuple(
        _violation(block, line, name=name, category=category)
        for line, name, exempt in names
        if _classify(name, exempt) == category
    )


# [L2] (Identifier, Exempt) For Every Function Binding; Test Items Are Exempt From Vague Names
def _function_bindings(block: ParsedBlock) -> list[tuple[TreeSitterNode, bool]]:
    found: list[tuple[TreeSitterNode, bool]] = []
    for entry in block_functions(block):
        in_test = is_test_item(block, entry)
        bindings = collect_bindings(block, entry.node)
        found.extend((ident, exempt or in_test) for ident, exempt in bindings)
    return found


# [L3] Which LLM-03 Category A Binding Name Falls Into (or None)
def _classify(name: str, exempt_vague: bool) -> str | None:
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


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(VAGUE_SPEC, check_vague_names),
    BlockRule(SINGLE_SPEC, check_single_char_names),
)
