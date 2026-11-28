"""Module import extraction (raw import targets per language) from a parsed CST."""

from __future__ import annotations

import re

from topdown.core.ir.nodes import node_text
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

QUOTED_IMPORT_PATTERN = re.compile(r"""["']([^"']+)["']""")
PY_FROM_PATTERN = re.compile(r"\bfrom\s+([A-Za-z0-9_.]+)\s+import\b")
PY_IMPORT_PATTERN = re.compile(r"\bimport\s+(.+)")
RUST_GROUP_PATTERN = re.compile(r"\buse\s+([A-Za-z0-9_:]+)::\{([^}]+)\}")
RUST_SINGLE_PATTERN = re.compile(r"\buse\s+([A-Za-z0-9_:]+)")
SWIFT_IMPORT_PATTERN = re.compile(
    r"\bimport\s+(?:(?:typealias|struct|class|enum|protocol|let|var|func)\s+)?([A-Za-z0-9_.]+)"
)


# [L0] Extract (1-Based Line, Import Target) Pairs In Source Order
def extract_imports(
    root_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> tuple[tuple[int, str], ...]:
    found: list[tuple[int, str]] = []
    for node in _import_nodes(root_node, spec):
        target_node = (
            node.child_by_field_name("source") if node.type == "export_statement" else node
        )
        if target_node is None:
            continue
        text = node_text(source_bytes, target_node)
        line_no = target_node.start_point[0] + 1
        found.extend((line_no, token) for token in _targets_for_node(node.type, text, spec.name))
    return tuple(sorted(found, key=lambda pair: pair[0]))


# [L1] Targets For One Node (Re-Exports Use Quoted Sources)
def _targets_for_node(node_type: str, text: str, lang_name: str) -> list[str]:
    if node_type == "export_statement":
        return QUOTED_IMPORT_PATTERN.findall(text)
    return parse_import_targets(text, lang_name)


# [L2] Parse Import Target Strings For One Import Statement
def parse_import_targets(text: str, lang_name: str) -> list[str]:
    if lang_name == "python":
        return _python_targets(text)
    if lang_name == "rust":
        return _rust_targets(text)
    if lang_name == "swift":
        match = SWIFT_IMPORT_PATTERN.search(text)
        return [match.group(1)] if match else []
    return QUOTED_IMPORT_PATTERN.findall(text)


# [L3] Import Nodes Without Descending Into Them
def _import_nodes(root_node: TreeSitterNode, spec: LanguageSpec) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack: list[TreeSitterNode] = [root_node]
    while stack:
        node = stack.pop()
        if node.type in spec.import_nodes:
            found.append(node)
        else:
            stack.extend(node.named_children)
    return found


# [L3] Python `from x import y` / `import a, b` Targets
def _python_targets(text: str) -> list[str]:
    from_match = PY_FROM_PATTERN.search(text)
    if from_match:
        return [from_match.group(1)]
    imp_match = PY_IMPORT_PATTERN.search(text)
    if not imp_match:
        return []
    return [part.strip().split()[0] for part in imp_match.group(1).split(",") if part.strip()]


# [L3] Rust `use a::b;` / `use a::{b, c};` Targets
def _rust_targets(text: str) -> list[str]:
    group_match = RUST_GROUP_PATTERN.search(text)
    if group_match:
        prefix = group_match.group(1).lstrip(":")
        return [
            f"{prefix}::{entry.strip().split()[0]}"
            for entry in group_match.group(2).split(",")
            if entry.strip()
        ]
    single = RUST_SINGLE_PATTERN.search(text)
    return [single.group(1).lstrip(":")] if single else []
