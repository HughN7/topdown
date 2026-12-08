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


class MemberView(NamedTuple):
    """One member's tier bounds and same-type edges, read from its member tier graph."""

    valid_tiers: tuple[str, ...]
    callers: tuple[str, ...]
    callees: tuple[str, ...]


NO_MEMBER_VIEW = MemberView((), (), ())
NO_FUNCTIONS_LINE = "  (no top-level functions)"


# Outline JSON Payload For One File (legacy --outline --json element; label overrides path)
def outline_payload(parsed: ParsedFile, label: str | None = None) -> dict[str, object]:
    functions = _file_rows(parsed)
    members = _file_members(parsed)
    return {"path": label or parsed.rel_posix_path, "functions": functions, "members": members}


# Outline Text For One File (legacy --outline block; label overrides the heading path)
def render_outline_text(parsed: ParsedFile, label: str | None = None) -> str:
    lines = [label or parsed.rel_posix_path]
    functions = _file_rows(parsed)
    members = _file_members(parsed)
    if not functions and not members:
        lines.append(NO_FUNCTIONS_LINE)
        return "\n".join(lines)
    lines.extend(_format_row(row) for row in functions)
    lines.extend(_format_row(row, is_member=True) for row in members)
    return "\n".join(lines)


# Outline Rows For Every Block Of One Parsed File, In Block Order
def _file_rows(parsed: ParsedFile) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in parsed.blocks:
        rows.extend(_block_rows(block))
    return rows


# Outline Rows For One Parsed Block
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


# Member Outline Rows For Every Block Of One Parsed File, Owner-Qualified, In Block Order
def _file_members(parsed: ParsedFile) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in parsed.blocks:
        views = _graph_views(block)
        for owner, entry in owned_members(block):
            rows.append(_member_row(block, owner, entry, views))
    return rows


# (Owner Name, Entry) Pairs For The Members That One Block Lists, In Block Order
def owned_members(block: ParsedBlock) -> list[tuple[str, FunctionEntry]]:
    if not adapter_for(block.spec.name).outline_members:
        return []
    owned = [(_owner_label(block, entry), entry) for entry in block.member_functions]
    return [(owner, entry) for owner, entry in owned if owner is not None]


# Owner Name Of A Member: Its Nearest Class, Impl Or Type, Unless Another Function Comes First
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


# Tier Bounds And Same-Type Edges Of Each Member Node In The Member Tier Graphs
def _graph_views(block: ParsedBlock) -> dict[FnKey, MemberView]:
    views: dict[FnKey, MemberView] = {}
    for graph in member_tier_graphs(block):
        keys: list[FnKey] = [(entry.name, entry.start_line) for entry in graph.members]
        dist = compute_all_pairs_longest_paths(keys, graph.call_graph)
        bounds = compute_tier_bounds(
            keys, dist, declared_tags=block.declared_tags, call_graph=graph.call_graph
        )
        for key in keys:
            callers = {src[0] for src in keys if key in graph.call_graph.get(src, set())}
            callees = {dst[0] for dst in graph.call_graph.get(key, set())}
            views[key] = MemberView(
                tuple(bounds[key].valid_tiers), tuple(sorted(callers)), tuple(sorted(callees))
            )
    return views


# Outline Row For One Member Named Owner.method; Exempt Members Carry No Graph View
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


# Format One Function Or Member Outline Row
def _format_row(row: dict[str, object], *, is_member: bool = False) -> str:
    tagged = row["declared_tier"] is not None
    if is_member:
        prefix = f"[member] {_kind_prefix(row)}"
        badge = "[entry] " if tagged else ""
    else:
        prefix = _kind_prefix(row)
        badge = "[entry]" if tagged else "[-]"
        badge += " "
    span = f"(L{row['start_line']}-L{row['end_line']}, {row['line_count']}L)"
    return f"  {prefix}{badge}{row['name']} {span}{_relation_text(row)}"


# `[script_kind] ` Prefix For Rows Read From A Svelte Script Block, Else Empty
def _kind_prefix(row: dict[str, object]) -> str:
    kind = row.get("script_kind")
    return f"[{kind}] " if isinstance(kind, str) and kind else ""


# ` <- callers -> callees` Suffix, Each Part Only When Non-Empty
def _relation_text(row: dict[str, object]) -> str:
    callers = [str(name) for name in items(row["callers"])]
    callees = [str(name) for name in items(row["callees"])]
    callers_part = f" <- {', '.join(callers)}" if callers else ""
    callees_part = f" -> {', '.join(callees)}" if callees else ""
    return f"{callers_part}{callees_part}"
