"""Module call graph and declared [L0..L3] tier tags collected once at IR build time."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.ir.comments import TAG_LOOKALIKE_PATTERN, TIER_TAG_PATTERN
from topdown.core.ir.headers import AnchorHeader, entry_anchor_headers, function_anchors
from topdown.core.models import (
    CallGraph,
    DeclaredTags,
    FnKey,
    FunctionEntry,
    LookalikeTag,
    OverloadSpan,
    Violation,
)
from topdown.core.roles.recursion import swift_tail_callee
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode


class ModuleTierContext(NamedTuple):
    """Call graph, declared tier tags, multi-tag violations, and the keys that had several tags."""

    call_graph: CallGraph
    declared_tags: DeclaredTags
    multi_tag_violations: tuple[Violation, ...]
    multi_tag_keys: frozenset[FnKey]
    lookalike_tags: tuple[LookalikeTag, ...] = ()


class CollectedTags(NamedTuple):
    """Declared tags, multi-tag findings and keys, and lookalike comments of one function group."""

    declared: DeclaredTags
    violations: list[Violation]
    multi_keys: set[FnKey]
    lookalikes: list[LookalikeTag]


class TagScan(NamedTuple):
    """Source facts that every tier-tag scan over one module shares."""

    file_path: str
    raw_lines: tuple[str, ...]
    line_comment_lines: frozenset[int]


# [L0] Collect Module Tier Context
def collect_module_tier_context(
    top_functions: Sequence[FunctionEntry],
    member_functions: Sequence[FunctionEntry],
    source_bytes: bytes,
    *,
    file_path: str,
    spec: LanguageSpec,
    comment_sets: tuple[frozenset[int], frozenset[int]],
) -> ModuleTierContext:
    line_comment_lines, comment_lines = comment_sets
    raw_lines = tuple(source_bytes.decode("utf-8", errors="replace").split("\n"))
    scan = TagScan(file_path, raw_lines, line_comment_lines)
    call_graph = _build_call_graph(top_functions, source_bytes, spec)
    extra_spans = [
        OverloadSpan(end_ln, end_ln, end_ln) for end_ln in _member_end_lines(member_functions)
    ]
    top_headers = entry_anchor_headers(
        top_functions,
        extra_spans,
        raw_lines=raw_lines,
        comment_lines=comment_lines,
        lang_name=spec.name,
    )
    top_spans: list[OverloadSpan] = []
    for entry in top_functions:
        top_spans.extend(function_anchors(entry))
    member_headers = entry_anchor_headers(
        member_functions,
        top_spans,
        raw_lines=raw_lines,
        comment_lines=comment_lines,
        lang_name=spec.name,
    )
    top = _collect_tags(top_functions, top_headers, scan)
    member = _collect_tags(member_functions, member_headers, scan)
    return ModuleTierContext(
        call_graph,
        {**top.declared, **member.declared},
        (*top.violations, *member.violations),
        frozenset(top.multi_keys | member.multi_keys),
        (*top.lookalikes, *member.lookalikes),
    )


# [L1] Declared Tag, Multi-Tag Violation, And Multi-Tag Key For Every Function Of One Group
def _collect_tags(
    entries: Sequence[FunctionEntry], headers: Sequence[AnchorHeader], scan: TagScan
) -> CollectedTags:
    declared: DeclaredTags = {}
    violations: list[Violation] = []
    multi_keys: set[FnKey] = set()
    lookalikes: list[LookalikeTag] = []
    for entry, (header_lines, _anchors) in zip(entries, headers, strict=True):
        candidates = header_lines & scan.line_comment_lines
        tag_val, has_multiple = _function_tier_tags(scan.raw_lines, candidates)
        key: FnKey = (entry.name, entry.start_line)
        declared[key] = tag_val
        if has_multiple:
            multi_keys.add(key)
            violations.append(_multi_tag_violation(entry, scan.file_path))
        if tag_val is None and not has_multiple:
            lookalikes.extend(_lookalikes_of(key, candidates, scan.raw_lines))
    return CollectedTags(declared, violations, multi_keys, lookalikes)


# [L2] The Lookalike Tag Comments Among One Function's Header Comment Lines
def _lookalikes_of(
    key: FnKey, candidate_lines: frozenset[int], raw_lines: tuple[str, ...]
) -> list[LookalikeTag]:
    found: list[LookalikeTag] = []
    for line_no in sorted(candidate_lines):
        match = (
            TAG_LOOKALIKE_PATTERN.match(raw_lines[line_no - 1])
            if 1 <= line_no <= len(raw_lines)
            else None
        )
        if match is not None:
            found.append(LookalikeTag(key, line_no, match.group(1)))
    return found


# [L1] Map Each Top-Level Function To Its Local Callees (Self Calls Excluded)
def _build_call_graph(
    top_functions: Sequence[FunctionEntry], source_bytes: bytes, spec: LanguageSpec
) -> CallGraph:
    fn_lines: dict[FnKey, int] = {
        (fn_entry.name, fn_entry.start_line): fn_entry.start_line for fn_entry in top_functions
    }
    keys_by_name: dict[str, list[FnKey]] = {}
    for fn_key in fn_lines:
        keys_by_name.setdefault(fn_key[0], []).append(fn_key)
    return {
        (entry.name, entry.start_line): collect_local_calls(
            entry.node, source_bytes, spec=spec, keys_by_name=keys_by_name
        )
        - {(entry.name, entry.start_line)}
        for entry in top_functions
    }


# [L2] Local Call Targets Reachable From One Function Body
def collect_local_calls(
    fn_node: TreeSitterNode,
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    keys_by_name: dict[str, list[FnKey]],
) -> set[FnKey]:
    callees: set[FnKey] = set()
    stack = _call_scan_roots(fn_node, spec)
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type not in spec.call_nodes:
            continue
        callee_node = node.child_by_field_name("function") or (
            node.named_children[0] if node.named_children else None
        )
        if spec.name == "swift":
            callee_node = swift_tail_callee(callee_node)
        if callee_node is not None:
            callee_text = source_bytes[callee_node.start_byte : callee_node.end_byte]
            callees.update(keys_by_name.get(callee_text.decode("utf-8", errors="replace"), ()))
    return callees


# [L3] Body, Parameter Default, And Swift Default Value Roots To Scan For Calls
def _call_scan_roots(fn_node: TreeSitterNode, spec: LanguageSpec) -> list[TreeSitterNode]:
    body = fn_node.child_by_field_name("body")
    params_node = fn_node.child_by_field_name("parameters")
    param_children = params_node.children if params_node is not None else ()
    defaults = [
        default
        for param in param_children
        if param.type in spec.param_nodes
        and (default := param.child_by_field_name("value") or param.child_by_field_name("right"))
        is not None
    ]
    swift = []
    if spec.name == "swift":
        swift = [
            child
            for idx, child in enumerate(fn_node.children)
            if fn_node.field_name_for_child(idx) == "default_value"
        ]
    return ([body] if body is not None else []) + defaults + swift


# [L3] End Lines Of Member Functions And Their Absorbed Overload Stubs
def _member_end_lines(member_functions: Sequence[FunctionEntry]) -> list[int]:
    end_lines = [entry.end_line for entry in member_functions]
    for entry in member_functions:
        for anchor in entry.overload_anchors:
            end_lines.append(anchor.end_line)
    return end_lines


# [L3] Extract The Single Declared Tier Tag (Or Report Several)
def _function_tier_tags(
    raw_lines: tuple[str, ...], candidate_lines: frozenset[int]
) -> tuple[int | None, bool]:
    tiers = [
        int(match.group(1))
        for line_no in sorted(candidate_lines)
        if 1 <= line_no <= len(raw_lines)
        and (match := TIER_TAG_PATTERN.match(raw_lines[line_no - 1])) is not None
    ]
    if len(tiers) > 1:
        return None, True
    return (tiers[0] if tiers else None), False


# [L3] Violation For A Function Carrying More Than One Tier Tag
def _multi_tag_violation(entry: FunctionEntry, file_path: str) -> Violation:
    return Violation(
        file_path,
        entry.start_line,
        "CANON-01",
        f"'{entry.name}' has multiple tier tags -> keep a single [L0]..[L3] tag.",
        "tier-tag",
    )
