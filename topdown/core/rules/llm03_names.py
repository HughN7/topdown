"""LLM-03: vague names and single-character names across parameters and locals."""

from __future__ import annotations

import re

from topdown.core.config import TopdownConfig
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon03_walk import block_functions, line_of, text_of, violation_at
from topdown.core.rules.llm03_bindings import (
    CALLBACK_OWNERS,
    Binding,
    collect_bindings,
    collect_callback_bindings,
)
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_item
from topdown.core.ts_node import TreeSitterNode

VAGUE_NOUNS = frozenset({"data", "info", "item", "temp", "result", "handler"})
EXEMPT_NAMES = frozenset({"_", "self", "cls", "this"})
ANY_POSITION_IDIOMS = frozenset({"x", "y", "z"})
LOOP_INDEX_IDIOMS = frozenset({"i", "j", "k"})
COMPARATOR_IDIOMS = frozenset({"a", "b"})
# `err` is longer than one character, so only `e` ever reaches the single-char check.
HANDLER_IDIOMS = frozenset({"e"})
SHORT_CLOSURE_LINES = 3
LOOP_NODES = frozenset(
    {"for_statement", "for_in_statement", "for_expression", "for_in_clause", "range_clause"}
)
BODY_NODES = frozenset(
    {
        "block",
        "statement_block",
        "statement_list",
        "statements",
        "function_body",
        "compound_statement",
    }
)
FUNCTION_NODES = frozenset(
    {
        "function_declaration",
        "function_definition",
        "function_item",
        "method_definition",
        "method_declaration",
    }
)
BOUNDARY_NODES = BODY_NODES | FUNCTION_NODES
CLOSURE_NODES = CALLBACK_OWNERS | frozenset({"func_literal", "closure_expression"})
LOOP_HEADER_DEPTH = 5
TYPE_WORD = re.compile(r"[\s:&*?!]*(?:mut\s+)?(\w+)[\s?!]*")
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
    adapter = adapter_for(block.spec.name)
    unique = {
        ident.start_byte: (ident, exempt_vague)
        for ident, exempt_vague in (*_function_bindings(block), *collect_callback_bindings(block))
    }
    hits: list[Violation] = []
    for node, exempt_vague in unique.values():
        name = text_of(block, node)
        allowed = len(name) == 1 and single_char_allowed(name, (node, exempt_vague), adapter)
        exempt = exempt_vague or (name in VAGUE_NOUNS and _named_after_type(node, name))
        if _category_of(name, allowed, exempt) == category:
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


# [L2] Whether A One-Letter Binding Is An Allowed Idiom For Its Language (spec 7.0.5.2)
def single_char_allowed(name: str, binding: Binding, adapter: LanguageAdapter) -> bool:
    node = binding[0]
    if name in ANY_POSITION_IDIOMS or name in adapter.single_char_ok:
        return True
    if adapter.name == "swift" and _in_swift_tuple_for(node):
        return True
    if name in LOOP_INDEX_IDIOMS and _in_loop_header(node):
        return True
    closure = _closure_owner(node)
    return closure is not None and _closure_idiom(name, closure)


# [L2] Vague Binding Named After Its Declared Type (`data: Data`), Own Or Grandparent Declaration
def _named_after_type(node: TreeSitterNode, name: str) -> bool:
    parent = node.parent
    grandparent = parent.parent if parent is not None else None
    texts = (_declared_type(parent), _declared_type(grandparent))
    return any(_type_word(text) == name for text in texts)


# [L3] Category Of One Name Given Its Idiom And Vague-Name Exemptions (None When Not Flagged)
def _category_of(name: str, allowed: bool, exempt_vague: bool) -> str | None:
    if name in EXEMPT_NAMES:
        return None
    if len(name) == 1:
        return None if allowed else "single-char"
    return "vague-name" if name in VAGUE_NOUNS and not exempt_vague else None


# [L3] Build The Category-Specific LLM-03 Violation
def _violation(block: ParsedBlock, line: int, *, name: str, category: str) -> Violation:
    label = "Vague" if category == "vague-name" else "Single-char"
    spec = VAGUE_SPEC if category == "vague-name" else SINGLE_SPEC
    message = f"{label} name '{name}' -> use a descriptive domain noun."
    return violation_at(block, line, spec, message=message)


# [L3] Loop-Index Idiom: The Binding Sits In A `for` Header (The Walk Stops At The Loop Body)
def _in_loop_header(node: TreeSitterNode) -> bool:
    current = node.parent
    for _ in range(LOOP_HEADER_DEPTH):
        if current is None or current.type in BOUNDARY_NODES:
            return False
        if current.type in LOOP_NODES:
            return True
        current = current.parent
    return False


# [L3] Swift `for (a, b) in` Tuple Binding: A Nested Pattern Directly Under A for Item
def _in_swift_tuple_for(node: TreeSitterNode) -> bool:
    depth = 0
    current = node.parent
    while current is not None and current.type == "pattern":
        depth += 1
        current = current.parent
    return depth >= 2 and current is not None and current.type == "for_statement"


# [L3] The Closure Whose Parameter List Declares This Binding (None For Body Locals)
def _closure_owner(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type not in BOUNDARY_NODES:
        if current.type in CLOSURE_NODES:
            return current
        current = current.parent
    return None


# [L3] Idioms Allowed Only As Closure Parameters: Two-Parameter Comparators, `e`, Short Closures
def _closure_idiom(name: str, closure: TreeSitterNode) -> bool:
    params = closure.child_by_field_name("parameters")
    param_count = 1 if params is None else len(params.named_children)
    if name in COMPARATOR_IDIOMS and param_count == 2:
        return True
    if name in HANDLER_IDIOMS:
        return True
    return closure.end_point[0] - closure.start_point[0] + 1 <= SHORT_CLOSURE_LINES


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


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(VAGUE_SPEC, check_vague_names),
    BlockRule(SINGLE_SPEC, check_single_char_names),
)
