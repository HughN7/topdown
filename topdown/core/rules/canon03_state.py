"""CANON-03/state-candidate: parallel lifecycle booleans that should be one explicit state."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.canon03_state_decls import declared_flags
from topdown.core.rules.canon03_state_py import class_flags, function_flags
from topdown.core.rules.canon03_walk import (
    FUNCTION_LIKE,
    block_functions,
    iter_nodes,
    line_of,
    scoped_outcome,
    text_of,
    violation_at,
)
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

SPEC = RuleSpec("CANON-03", "state-candidate")
BOUNDARY_TYPES = FUNCTION_LIKE | frozenset(
    {
        "class_body",
        "class_definition",
        "interface_body",
        "object_type",
        "struct_type",
        "struct_item",
        "class_declaration",
    }
)
CONTAINER_TYPES = {
    "python": frozenset({"class_definition"}),
    "typescript": frozenset({"class_body", "interface_body", "object_type"}),
    "tsx": frozenset({"class_body", "interface_body", "object_type"}),
    "javascript": frozenset({"class_body"}),
    "rust": frozenset({"struct_item"}),
    "swift": frozenset({"class_body"}),
    "go": frozenset({"struct_type"}),
}
TARGETS = {
    "python": "an Enum or Literal union",
    "typescript": "a discriminated union",
    "tsx": "a discriminated union",
    "javascript": "a discriminated union",
    "rust": "a Rust enum",
    "swift": "a Swift enum",
    "go": "a typed state constant set",
}


class Scope(NamedTuple):
    """A class/struct/interface/script scope with its ordered lifecycle boolean names."""

    anchor: TreeSitterNode
    label: str
    flags: list[str]


# [L0] CANON-03/state-candidate Across Functions, Classes, Interfaces, Structs, And Svelte Scripts
def check_state_candidates(block: ParsedBlock) -> RuleOutcome:
    per_function = [(entry, _function_flags(block, entry.node)) for entry in block_functions(block)]
    direct = [
        _violation(block, entry.start_line, scope=f"function {entry.name}", flags=flags)
        for entry, flags in per_function
        if len(flags) >= 2
    ]
    scoped = [
        (
            scope.anchor,
            _violation(block, line_of(scope.anchor), scope=scope.label, flags=scope.flags),
        )
        for scope in _container_scopes(block)
        if len(scope.flags) >= 2
    ]
    outcome = scoped_outcome(block, scoped)
    return RuleOutcome((*direct, *outcome.violations), outcome.used_directive_lines)


# [L1] Lifecycle Names Owned By One Function
def _function_flags(block: ParsedBlock, fn_node: TreeSitterNode) -> list[str]:
    if block.spec.name == "python":
        return function_flags(block, fn_node)
    declared = [declared_flags(block, node) for node in _owned_nodes(fn_node)]
    return _unique_flags(declared)


# [L1] Scopes For Classes/Interfaces/Structs, Plus The Svelte Component Script
def _container_scopes(block: ParsedBlock) -> list[Scope]:
    kinds = CONTAINER_TYPES.get(block.spec.name, frozenset())
    scopes = [
        _container_scope(block, node) for node in iter_nodes(block.root_node) if node.type in kinds
    ]
    if block.script_kind is not None:
        scopes.append(_script_scope(block))
    return [scope for scope in scopes if scope.flags]


# [L2] Scope For One Container Node
def _container_scope(block: ParsedBlock, node: TreeSitterNode) -> Scope:
    if block.spec.name == "python":
        return Scope(node, f"class {_name_of(block, node)}", class_flags(block, node))
    owner = node.parent
    wrapped = node.type in {"class_body", "struct_type", "interface_body"} and owner is not None
    anchor = owner if wrapped and owner is not None else node
    declared = [declared_flags(block, owned) for owned in _owned_nodes(node)]
    flags = _unique_flags(declared)
    return Scope(anchor, f"{_kind_word(node)} {_name_of(block, anchor)}".strip(), flags)


# [L2] Svelte Component Script Scope Anchored At Its First Declaration
def _script_scope(block: ParsedBlock) -> Scope:
    declared = [(node, declared_flags(block, node)) for node in _owned_nodes(block.root_node)]
    hits = [(node, names) for node, names in declared if names]
    anchor = hits[0][0] if hits else block.root_node
    flags = _unique_flags([names for _, names in hits])
    return Scope(anchor, "component script", flags)


# [L3] Flag Names Across Several Declarations, Each Once, In First-Seen Order
def _unique_flags(groups: list[list[str]]) -> list[str]:
    unique: dict[str, None] = {}
    for names in groups:
        for name in names:
            unique[name] = None
    return list(unique)


# [L3] Descendants Of A Scope Root Without Crossing Into Nested Scopes
def _owned_nodes(root: TreeSitterNode) -> list[TreeSitterNode]:
    found: list[TreeSitterNode] = []
    stack = list(reversed(root.named_children))
    while stack:
        node = stack.pop()
        if node.type in BOUNDARY_TYPES:
            continue
        found.append(node)
        stack.extend(reversed(node.named_children))
    return found


# [L3] Display Word For A Container Node
def _kind_word(node: TreeSitterNode) -> str:
    if node.type == "interface_body":
        return "interface"
    if node.type == "object_type":
        return "type"
    parent_type = node.parent.type if node.parent is not None else ""
    is_struct = node.type == "struct_item" or parent_type in {"type_spec", "struct_item"}
    return "struct" if is_struct else "class"


# [L3] Declared Name Of A Class/Struct/Interface Anchor (empty when anonymous)
def _name_of(block: ParsedBlock, anchor: TreeSitterNode) -> str:
    holder = anchor.parent if anchor.type == "object_type" and anchor.parent else anchor
    named = holder.child_by_field_name("name")
    return "" if named is None else text_of(block, named)


# [L3] Build The State-Candidate Violation For One Scope
def _violation(block: ParsedBlock, line: int, *, scope: str, flags: list[str]) -> Violation:
    target = TARGETS.get(block.spec.name, "an explicit state type")
    message = (
        f"Implicit state-machine candidate [scope: {scope}] ({', '.join(flags)}) "
        f"-> unify only genuinely mutually exclusive lifecycle phases into {target}; "
        "keep orthogonal facts separate."
    )
    return violation_at(block, line, SPEC, message=message, confidence="review-candidate")


BLOCK_RULES: tuple[PlainBlockRule, ...] = (PlainBlockRule(SPEC, check_state_candidates),)
