"""`--outline` payload and text rendering over the single-parse ParsedFile IR."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.lang_adapters import adapter_for
from topdown.core.models import FnKey, FunctionEntry, ParsedBlock, ParsedFile
from topdown.core.report.narrow import items
from topdown.core.report.tier_bounds import block_tier_bounds
from topdown.core.rules.canon01_member_graph import member_tier_graphs
from topdown.core.rules.canon01_order import OWNER_TYPES
from topdown.core.rules.canon01_tiers import compute_all_pairs_longest_paths, compute_tier_bounds

# Languages whose class members --outline and --xray list. Swift and Rust list theirs through
# LanguageAdapter.outline_members.
CLASS_MEMBER_LANGUAGES: frozenset[str] = frozenset({"python", "typescript", "tsx", "javascript"})


class MemberView(NamedTuple):
    """One member's tier bounds and same-type edges, read from its member tier graph."""

    valid_tiers: tuple[str, ...]
    callers: tuple[str, ...]
    callees: tuple[str, ...]


NO_MEMBER_VIEW = MemberView((), (), ())


# [L0] Outline JSON Payload For One File (legacy --outline --json element; label overrides path)
def outline_payload(parsed: ParsedFile, label: str | None = None) -> dict[str, object]:
    functions = _file_rows(parsed)
    members = _file_members(parsed)
    return {"path": label or parsed.rel_posix_path, "functions": functions, "members": members}


# [L0] Outline Text For One File (legacy --outline block; label overrides the heading path)
def render_outline_text(parsed: ParsedFile, label: str | None = None) -> str:
    lines = [label or parsed.rel_posix_path]
    functions = _file_rows(parsed)
    members = _file_members(parsed)
    if not functions and not members:
        lines.append("  (no top-level functions)")
        return "\n".join(lines)
    lines.extend(_format_row(row) for row in functions)
    lines.extend(_format_member(row) for row in members)
    return "\n".join(lines)


# [L1] Outline Rows For Every Block Of One Parsed File, In Block Order
def _file_rows(parsed: ParsedFile) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in parsed.blocks:
        rows.extend(_block_rows(block))
    return rows


# [L2] Outline Rows For One Parsed Block
def _block_rows(block: ParsedBlock) -> list[dict[str, object]]:
    bounds = block_tier_bounds(block)
    fn_keys: list[FnKey] = [(entry.name, entry.start_line) for entry in block.top_functions]
    rows: list[dict[str, object]] = []
    for entry in block.top_functions:
        key: FnKey = (entry.name, entry.start_line)
        tag = block.declared_tags.get(key)
        row: dict[str, object] = {
            "name": entry.name,
            "start_line": entry.start_line,
            "end_line": entry.end_line,
            "line_count": entry.end_line - entry.start_line + 1,
            "declared_tier": f"L{tag}" if tag is not None else None,
            "valid_tiers": list(bounds[key].valid_tiers),
            "callers": sorted(
                {src[0] for src in fn_keys if key in block.call_graph.get(src, set())}
            ),
            "callees": sorted({dst[0] for dst in block.call_graph.get(key, set())}),
        }
        if block.script_kind is not None:
            row["script_kind"] = block.script_kind
        rows.append(row)
    return rows


# [L1] Member Outline Rows For Every Block Of One Parsed File, Owner-Qualified, In Block Order
def _file_members(parsed: ParsedFile) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in parsed.blocks:
        views = _graph_views(block)
        for owner, entry in owned_members(block):
            rows.append(_member_row(block, owner, entry, views))
    return rows


# [L2] (Owner Name, Entry) Pairs For The Members That One Block Lists, In Block Order
def owned_members(block: ParsedBlock) -> list[tuple[str, FunctionEntry]]:
    adapter = adapter_for(block.spec.name)
    if block.spec.name not in CLASS_MEMBER_LANGUAGES and not adapter.outline_members:
        return []
    owned = [(_owner_label(block, entry), entry) for entry in block.member_functions]
    return [(owner, entry) for owner, entry in owned if owner is not None]


# [L3] Owner Name Of A Member: Its Nearest Class, Impl Or Type, Unless Another Function Comes First
def _owner_label(block: ParsedBlock, entry: FunctionEntry) -> str | None:
    current = entry.node.parent
    while current is not None and current.type not in OWNER_TYPES:
        if current.type in block.spec.function_nodes:
            return None
        current = current.parent
    if current is None:
        return None
    name_node = current.child_by_field_name("type" if current.type == "impl_item" else "name")
    if name_node is None:
        return None
    text = block.source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", "replace")
    return text.split("<", 1)[0].strip() or None


# [L2] Tier Bounds And Same-Type Edges Of Each Member Node In The Member Tier Graphs
def _graph_views(block: ParsedBlock) -> dict[FnKey, MemberView]:
    views: dict[FnKey, MemberView] = {}
    for graph in member_tier_graphs(block):
        keys: list[FnKey] = [(entry.name, entry.start_line) for entry in graph.members]
        dist = compute_all_pairs_longest_paths(keys, graph.call_graph)
        bounds = compute_tier_bounds(keys, dist, declared_tags=block.declared_tags)
        for key in keys:
            callers = {src[0] for src in keys if key in graph.call_graph.get(src, set())}
            callees = {dst[0] for dst in graph.call_graph.get(key, set())}
            views[key] = MemberView(
                tuple(bounds[key].valid_tiers), tuple(sorted(callers)), tuple(sorted(callees))
            )
    return views


# [L2] Outline Row For One Member Named Owner.method; Exempt Members Carry No Graph View
def _member_row(
    block: ParsedBlock,
    owner: str,
    entry: FunctionEntry,
    views: dict[FnKey, MemberView],
) -> dict[str, object]:
    key: FnKey = (entry.name, entry.start_line)
    tag = block.declared_tags.get(key)
    view = views.get(key, NO_MEMBER_VIEW)
    row: dict[str, object] = {
        "name": f"{owner}.{entry.name}",
        "owner": owner,
        "start_line": entry.start_line,
        "end_line": entry.end_line,
        "line_count": entry.end_line - entry.start_line + 1,
        "declared_tier": f"L{tag}" if tag is not None else None,
        "valid_tiers": list(view.valid_tiers),
        "callers": list(view.callers),
        "callees": list(view.callees),
    }
    if block.script_kind is not None:
        row["script_kind"] = block.script_kind
    return row


# [L1] Format One Outline Row
def _format_row(row: dict[str, object]) -> str:
    valid = [str(tier) for tier in items(row["valid_tiers"])]
    range_badge = f"[{valid[0]}..{valid[-1]}]" if len(valid) > 1 else "[invalid]"
    inferred = f"[{valid[0]}]" if len(valid) == 1 else range_badge
    declared = row["declared_tier"]
    badge = f"[{declared}]" if declared is not None else inferred
    return f"  {_kind_prefix(row)}{badge} {row['name']} {_span_text(row)}{_relation_text(row)}"


# [L1] Format One Member Outline Row: Same Fields As A Function Row, Under A [member] Marker
def _format_member(row: dict[str, object]) -> str:
    return (
        f"  [member] {_kind_prefix(row)}{_member_badge(row)}{row['name']} "
        f"{_span_text(row)}{_relation_text(row)}"
    )


# [L2] Tier Badge Of A Member: Its Declared Tier, Else Its Graph Range, Else Nothing
def _member_badge(row: dict[str, object]) -> str:
    declared = row["declared_tier"]
    if declared is not None:
        return f"[{declared}] "
    valid = [str(tier) for tier in items(row["valid_tiers"])]
    if not valid:
        return ""
    if len(valid) == 1:
        return f"[{valid[0]}] "
    return f"[{valid[0]}..{valid[-1]}] "


# [L2] `[script_kind] ` Prefix For Rows Read From A Svelte Script Block, Else Empty
def _kind_prefix(row: dict[str, object]) -> str:
    kind = row.get("script_kind")
    return f"[{kind}] " if isinstance(kind, str) and kind else ""


# [L2] `(Lstart-Lend, nL)` Span Text Shared By Function And Member Rows
def _span_text(row: dict[str, object]) -> str:
    return f"(L{row['start_line']}-L{row['end_line']}, {row['line_count']}L)"


# [L2] ` <- callers -> callees` Suffix, Each Part Only When Non-Empty
def _relation_text(row: dict[str, object]) -> str:
    callers = [str(name) for name in items(row["callers"])]
    callees = [str(name) for name in items(row["callees"])]
    callers_part = f" <- {', '.join(callers)}" if callers else ""
    callees_part = f" -> {', '.join(callees)}" if callees else ""
    return f"{callers_part}{callees_part}"
