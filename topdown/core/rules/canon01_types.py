"""CANON-01 type band: code lines of a type plus its same-file extensions/impls (provisional).

Type unit: a Python or TypeScript/JavaScript class; a Swift struct/class/enum/actor with every
same-file `extension <Name>`; a Rust struct/enum/union with every same-file `impl <Name>` and
`impl <Trait> for <Name>`. Over the max is type-lines (block); over the target is type-target
(warn, never promoted). Nested named types are separate units and their lines are subtracted from
the parent; inline test blocks are excluded; decorator/attribute lines and Python docstrings are
not counted, as in the function band. Qualified Swift extensions (`extension Outer.Inner`) aggregate
into the nested `Outer.Inner`. Types with no non-test function members are exempt. Controller
ruling (fix round 2): a test container (XCTestCase subclass, `@Suite` type, Rust `#[cfg(test)]`
mod) is exempt entirely, helpers included. A waiver may sit above a type's attribute or decorator
lines or between them and the keyword, as for functions.
Pure: no I/O.
"""

from __future__ import annotations

from collections import Counter
from typing import NamedTuple

from topdown.core.bands import Band, band_for
from topdown.core.config import TopdownConfig
from topdown.core.ir.zig_nodes import zig_container_name
from topdown.core.models import FunctionEntry, OverloadSpan, ParsedBlock, Violation
from topdown.core.rules.canon01_size import docstring_lines
from topdown.core.testing_scope import is_test_item
from topdown.core.ts_node import TreeSitterNode

TYPE_LANGUAGES: frozenset[str] = frozenset(
    {"python", "typescript", "tsx", "javascript", "swift", "rust", "zig"}
)
_DECLARATION_NODES: frozenset[str] = frozenset(
    {
        "class_definition",
        "class_declaration",
        "abstract_class_declaration",
        "struct_item",
        "enum_item",
        "union_item",
        "struct_declaration",
        "enum_declaration",
        "union_declaration",
        "opaque_declaration",
    }
)
_SWIFT_ROLES: dict[str, str] = {
    "struct": "decl",
    "class": "decl",
    "enum": "decl",
    "actor": "decl",
    "extension": "ext",
}
_ATTRIBUTE_NODES: frozenset[str] = frozenset(
    {"decorator", "attribute_item", "inner_attribute_item"}
)
_DOCSTRING_OWNERS: frozenset[str] = frozenset({"class_definition", "function_definition"})


_Scope = tuple[str, ...]


class TypeUnit(NamedTuple):
    name: str
    line: int
    code_lines: int
    has_functions: bool


class _Named(NamedTuple):
    name: str
    node: TreeSitterNode
    key: str


# [L0] Type Band Findings For One Module: type-lines Over The Max, Else type-target Over The Target
def type_band_violations(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    band = band_for(config.thresholds.bands, "type_lines", block.spec.name)
    found: list[Violation] = []
    for unit in collect_type_units(block):
        verdict = _band_verdict(unit, band) if unit.has_functions else None
        if verdict is not None:
            category, message = verdict
            found.append(Violation(block.file_path, unit.line, "CANON-01", message, category))
    return found


# [L1] The type-lines Or type-target Verdict For One Unit Against Its Band (None When Within)
def _band_verdict(unit: TypeUnit, band: Band) -> tuple[str, str] | None:
    if unit.code_lines > band.max:
        return "type-lines", _lines_message(unit.name, unit.code_lines, band.max)
    if unit.code_lines > band.target:
        return "type-target", _target_message(unit.name, unit.code_lines, band.target)
    return None


# [L3] type-lines Copy (Fixed Wording): Cap, Then How To Split By Responsibility
def _lines_message(name: str, count: int, cap: int) -> str:
    return (
        f"Type '{name}' is {count} code lines (cap {cap}). "
        "Split by responsibility: move one cohesive group of members into its own type "
        "or extension named for what it does."
    )


# [L3] type-target Copy (Fixed Wording): Warn Only, No Change Needed For This Alone
def _target_message(name: str, count: int, target: int) -> str:
    return (
        f"Type '{name}' is {count} code lines (target {target}). No change needed for this alone."
    )


# [L1] Type Units Of One Module (Empty For Languages Without Type Units, e.g. C and Go)
def collect_type_units(block: ParsedBlock) -> tuple[TypeUnit, ...]:
    if block.spec.name not in TYPE_LANGUAGES:
        return ()
    nodes = _type_nodes(block)
    declared = [named for role, named in nodes if role == "decl"]
    owner = _owner_lines(_unit_entries(nodes, declared))
    tests, members = _function_split(block)
    counts = _code_counts(block, owner, _excluded_lines(block, tests) | _structural_lines(block))
    with_functions = {owner[entry.start_line] for entry in members if entry.start_line in owner}
    return tuple(
        TypeUnit(
            named.name,
            named.node.start_point[0] + 1,
            counts.get(index, 0),
            index in with_functions,
        )
        for index, named in enumerate(declared)
        if named.node.start_point[0] + 1 not in block.cfg_test_lines
    )


# [L1] Declaration Span Of Each Type Unit: Node Start (Outer), Keyword Line (Start), End Line
def type_declaration_spans(block: ParsedBlock) -> tuple[OverloadSpan, ...]:
    if block.spec.name not in TYPE_LANGUAGES:
        return ()
    spans: list[OverloadSpan] = []
    for role, named in _type_nodes(block):
        line = named.node.start_point[0] + 1
        if role == "decl" and line not in block.cfg_test_lines:
            keyword = _keyword_line(named.node)
            spans.append(OverloadSpan(line, keyword, named.node.end_point[0] + 1))
    return tuple(spans)


# [L3] 1-Based Line Of A Declaration's Keyword (Swift) Or Name, Past Attribute Lines In The Node
def _keyword_line(node: TreeSitterNode) -> int:
    anchor = node.child_by_field_name("declaration_kind")
    if anchor is None:
        anchor = node.child_by_field_name("name")
    return node.start_point[0] + 1 if anchor is None else anchor.start_point[0] + 1


# [L2] Declarations And Same-File Extensions/impls In Source Order (Nested Ones Included)
def _type_nodes(block: ParsedBlock) -> list[tuple[str, _Named]]:
    found: list[tuple[str, _Named]] = []
    stack: list[tuple[TreeSitterNode, _Scope]] = [(block.root_node, ())]
    while stack:
        node, outer = stack.pop()
        role = _role(node)
        scope = outer
        if role is not None:
            name = _type_name(node)
            found.append((role, _Named(name, node, ".".join((*outer, name)))))
            scope = (*outer, name)
        stack.extend((child, scope) for child in node.named_children)
    return sorted(found, key=lambda pair: pair[1].node.start_byte)


# [L2] Owner Entries: Each Declaration With Its Index, Then Same-File Extensions/impls Of Its Key
def _unit_entries(
    nodes: list[tuple[str, _Named]], declared: list[_Named]
) -> list[tuple[int, TreeSitterNode]]:
    first_index: dict[str, int] = {}
    for position, named in enumerate(declared):
        first_index.setdefault(named.key, position)
    entries = [(position, named.node) for position, named in enumerate(declared)]
    entries.extend(
        (first_index[named.key], named.node)
        for role, named in nodes
        if role == "ext" and named.key in first_index
    )
    return entries


# [L2] Owning Unit Index For Each Line: The Innermost Covering Node Wins (Tallest Nodes Paint First)
def _owner_lines(entries: list[tuple[int, TreeSitterNode]]) -> dict[int, int]:
    owner: dict[int, int] = {}
    tallest_first = sorted(
        entries, key=lambda entry: entry[1].end_point[0] - entry[1].start_point[0], reverse=True
    )
    for index, node in tallest_first:
        owner.update(dict.fromkeys(range(node.start_point[0] + 1, node.end_point[0] + 2), index))
    return owner


# [L2] Member Functions Split Into Test Items And The Rest
def _function_split(block: ParsedBlock) -> tuple[list[FunctionEntry], list[FunctionEntry]]:
    tests: list[FunctionEntry] = []
    members: list[FunctionEntry] = []
    for entry in block.member_functions:
        (tests if is_test_item(block, entry) else members).append(entry)
    return tests, members


# [L2] Lines Left Out Of Type Counts: Inline cfg(test) Spans And Test-Item Function Bodies
def _excluded_lines(block: ParsedBlock, tests: list[FunctionEntry]) -> frozenset[int]:
    lines = set(block.cfg_test_lines)
    for entry in tests:
        lines.update(range(entry.start_line, entry.end_line + 1))
    return frozenset(lines)


# [L2] Decorator, Attribute, And Python Docstring Lines Of The Block (Not Code, As Functions)
def _structural_lines(block: ParsedBlock) -> frozenset[int]:
    lines: set[int] = set()
    stack: list[TreeSitterNode] = [block.root_node]
    while stack:
        node = stack.pop()
        if _is_attribute(node) and _starts_line(block, node):
            lines.update(range(node.start_point[0] + 1, node.end_point[0] + 2))
        body = node.child_by_field_name("body") if node.type in _DOCSTRING_OWNERS else None
        if body is not None:
            lines |= docstring_lines(block, body)
        stack.extend(node.named_children)
    return frozenset(lines)


# [L3] Attribute Node Kinds: Decorators, Rust Attribute Items, And Swift Attributes In Modifiers
def _is_attribute(node: TreeSitterNode) -> bool:
    if node.type == "attribute":
        return node.parent is not None and node.parent.type == "modifiers"
    return node.type in _ATTRIBUTE_NODES


# [L3] True When Only Whitespace Precedes A Node On Its First Line (A Whole-Line Attribute)
def _starts_line(block: ParsedBlock, node: TreeSitterNode) -> bool:
    line_start = node.start_byte - node.start_point[1]
    return not block.source_bytes[line_start : node.start_byte].strip()


# [L2] Code Lines Per Owning Unit Index (Non-Blank, Non-Comment, Not Excluded)
def _code_counts(
    block: ParsedBlock, owner: dict[int, int], excluded: frozenset[int]
) -> Counter[int]:
    return Counter(
        index
        for line_no, index in owner.items()
        if line_no not in excluded and _is_code(block, line_no)
    )


# [L3] Role Of One Syntax Node For The Type Band: "decl", "ext", or None (Leaf)
def _role(node: TreeSitterNode) -> str | None:
    if node.type == "impl_item":
        return "ext"
    kind = node.child_by_field_name("declaration_kind")
    if kind is not None:
        return _SWIFT_ROLES.get(kind.type)
    if node.type not in _DECLARATION_NODES:
        return None
    named = node.child_by_field_name("name") or zig_container_name(node)
    return None if named is None else "decl"


# [L3] Type Name Of A Declaration Or Extension: name Field (Rust impl: type Field), Generics Dropped
def _type_name(node: TreeSitterNode) -> str:
    field = node.child_by_field_name("type" if node.type == "impl_item" else "name")
    if field is None and node.type.endswith("_declaration"):
        field = zig_container_name(node)
    raw = b"" if field is None else (field.text or b"")
    return raw.decode("utf-8", errors="replace").split("<", 1)[0].rsplit("::", 1)[-1].strip()


# [L3] True When A 1-Based Line Holds Code: Inside The File, Not Blank, Not A Comment Line
def _is_code(block: ParsedBlock, line_no: int) -> bool:
    in_file = 0 < line_no <= len(block.raw_lines)
    return (
        in_file
        and line_no not in block.comment_lines
        and bool(block.raw_lines[line_no - 1].strip())
    )
