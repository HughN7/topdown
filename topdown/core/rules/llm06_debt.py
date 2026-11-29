"""LLM-06: debt markers (unlinked TODO/FIXME comments, dead private top-level functions)."""

from __future__ import annotations

import re
from typing import Literal

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.package_privacy import PACKAGE_PRIVATE_BY_CONVENTION
from topdown.core.rules.llm06_private import (
    DeclSpans,
    build_decl_spans,
    declares_child_module_files,
    extract_python_all_exports,
    is_in_decl_spans,
    is_private_function,
)
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_path
from topdown.core.ts_node import TreeSitterNode

TODO_MARKER_PATTERN = re.compile(r"\b(?:TODO|FIXME)\b")
NON_TICKET_PREFIXES = "CANON|LLM|UTF|PEP|ISO|HTTP|RFC|CVE"
TODO_LINK_PATTERN = re.compile(
    r"(?:#\d+"
    rf"|(?<![A-Za-z0-9_])(?!(?:{NON_TICKET_PREFIXES})-\d)[A-Z][A-Z0-9]{{1,9}}-\d+"
    r"|https?://|gh-\d+|issue\s*#?\d+)"
)
IDENT_USAGE_NODES = frozenset(
    {
        "identifier",
        "simple_identifier",
        "shorthand_property_identifier",
        "shorthand_property_identifier_pattern",
    }
)
TODO_MESSAGE = (
    "Unlinked TODO/FIXME comment -> resolve it or link an issue/ticket reference "
    "(#123, PROJ-42, or URL)."
)


# [L0] LLM-06/unlinked-todo: Debt-Marker Comment Lines Without A Real Issue Reference
def check_unlinked_todos(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if is_test_path(block.file_path, config):
        return RuleOutcome((), frozenset())
    found: list[Violation] = []
    for node in _nodes_of_types(block.root_node, block.spec.comment_nodes):
        text = block.source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        base = node.start_point[0] + 1
        found.extend(_todo_violations(block, text, base))
    return RuleOutcome(tuple(found), frozenset())


# [L0] LLM-06/dead-private: Private Top-Level Function Nothing In The Module References
def check_dead_private(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    spec = block.spec
    # Class-private methods are not candidates here (top_functions only), so they stay unchecked.
    if (
        not block.top_functions
        or spec.name == "go"
        or is_test_path(block.file_path, config)
        or declares_child_module_files(block)
    ):
        return RuleOutcome((), frozenset())
    exported = (
        extract_python_all_exports(block.root_node, block.source_bytes)
        if spec.name == "python"
        else frozenset()
    )
    candidates = [
        entry
        for entry in block.top_functions
        if is_private_function(entry, spec=spec, exported_all=exported)
    ]
    names = {entry.name for entry in candidates}
    used = _used_names(block, names)
    confidence = _confidence(spec.name)
    found = [
        Violation(
            block.file_path,
            entry.start_line,
            "LLM-06",
            f"Private helper '{entry.name}' appears unused in this module "
            "-> delete it or reference it directly.",
            category="dead-private",
            confidence=confidence,
        )
        for entry in candidates
        if entry.name not in used
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L3] Package-Private Languages Yield Review Candidates, Which The Row Demotes To warn
def _confidence(language: str) -> Literal["structural", "review-candidate"]:
    # A sibling module may import a module-level `_name`, which one file cannot prove unused.
    return "review-candidate" if language in PACKAGE_PRIVATE_BY_CONVENTION else "structural"


# [L1] Candidate Names Referenced By Calls, Identifiers Outside Their Own Span, Or Siblings
def _used_names(block: ParsedBlock, names: set[str]) -> set[str]:
    if not names:
        return set()
    spans = build_decl_spans(block.top_functions, names)
    used = {callee[0] for callees in block.call_graph.values() for callee in callees} & names
    for ident in _nodes_of_types(block.root_node, IDENT_USAGE_NODES):
        name = block.source_bytes[ident.start_byte : ident.end_byte].decode("utf-8", "replace")
        if name in names - used and not _inside_own_declaration(ident, name, spans):
            used.add(name)
    if block.external_text:
        used |= {name for name in names - used if _mentioned(name, block.external_text)}
    return used


# [L1] One Violation Per Unlinked Debt-Marker Line Of A Comment Node
def _todo_violations(block: ParsedBlock, text: str, base_line: int) -> list[Violation]:
    return [
        Violation(block.file_path, base_line + offset, "LLM-06", TODO_MESSAGE, "unlinked-todo")
        for offset, raw_line in enumerate(text.splitlines())
        if (base_line + offset) not in block.cfg_test_lines
        and TODO_MARKER_PATTERN.search(raw_line)
        and not TODO_LINK_PATTERN.search(raw_line)
    ]


# [L3] Nodes Of The Given Types Anywhere In The Tree
def _nodes_of_types(root: TreeSitterNode, node_types: frozenset[str]) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack: list[TreeSitterNode] = [root]
    while stack:
        node = stack.pop()
        if node.type in node_types:
            found.append(node)
        stack.extend(reversed(node.named_children))
    return found


# [L3] Identifier That Merely Spells The Function's Own Declaration
def _inside_own_declaration(ident: TreeSitterNode, name: str, spans: DeclSpans) -> bool:
    return is_in_decl_spans(
        ident, spans.byte_spans.get(name, ()), spans.overload_spans.get(name, ())
    )


# [L3] Whether A Name Appears As A Word In Markup Or Sibling Script Text
def _mentioned(name: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(name)}\b", text) is not None


BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(RuleSpec("LLM-06", "unlinked-todo"), check_unlinked_todos),
    BlockRule(RuleSpec("LLM-06", "dead-private"), check_dead_private),
)
