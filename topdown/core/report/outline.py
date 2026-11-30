"""`--outline` payload and text rendering over the single-parse ParsedFile IR."""

from __future__ import annotations

from topdown.core.lang_adapters import adapter_for
from topdown.core.models import FnKey, ParsedBlock, ParsedFile
from topdown.core.report.narrow import items
from topdown.core.report.tier_bounds import block_tier_bounds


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


# [L1] Member Outline Rows For Every Block Of One Parsed File, In Block Order
def _file_members(parsed: ParsedFile) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in parsed.blocks:
        rows.extend(_member_rows(block))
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


# [L2] Member Outline Rows For One Parsed Block; Empty Unless The Language Lists Members
def _member_rows(block: ParsedBlock) -> list[dict[str, object]]:
    if not adapter_for(block.spec.name).outline_members:
        return []
    rows: list[dict[str, object]] = []
    for entry in block.member_functions:
        key: FnKey = (entry.name, entry.start_line)
        tag = block.declared_tags.get(key)
        rows.append(
            {
                "name": entry.name,
                "start_line": entry.start_line,
                "end_line": entry.end_line,
                "line_count": entry.end_line - entry.start_line + 1,
                "declared_tier": f"L{tag}" if tag is not None else None,
            }
        )
    return rows


# [L1] Format One Outline Row
def _format_row(row: dict[str, object]) -> str:
    valid = [str(tier) for tier in items(row["valid_tiers"])]
    range_badge = f"[{valid[0]}..{valid[-1]}]" if len(valid) > 1 else "[invalid]"
    inferred = f"[{valid[0]}]" if len(valid) == 1 else range_badge
    declared = row["declared_tier"]
    badge = f"[{declared}]" if declared is not None else inferred
    kind = row.get("script_kind")
    prefix = f"[{kind}] " if isinstance(kind, str) and kind else ""
    callers = [str(name) for name in items(row["callers"])]
    callees = [str(name) for name in items(row["callees"])]
    callers_part = f" <- {', '.join(callers)}" if callers else ""
    callees_part = f" -> {', '.join(callees)}" if callees else ""
    span = f"(L{row['start_line']}-L{row['end_line']}, {row['line_count']}L)"
    return f"  {prefix}{badge} {row['name']} {span}{callers_part}{callees_part}"


# [L1] Format One Member Outline Row
def _format_member(row: dict[str, object]) -> str:
    declared = row["declared_tier"]
    badge = f"[{declared}] " if declared is not None else ""
    span = f"(L{row['start_line']}-L{row['end_line']}, {row['line_count']}L)"
    return f"  [member] {badge}{row['name']} {span}"
