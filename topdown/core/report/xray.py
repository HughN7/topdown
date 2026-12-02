"""Mechanical cross-boundary X-Ray payload and text rendering over ParsedFile."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.models import FnKey, FunctionEntry, ParsedBlock, ParsedFile
from topdown.core.report.narrow import dict_rows, items
from topdown.core.report.outline import owned_members
from topdown.core.report.xray_signals import NAMED_DEF_SCOPES, collect_scope_signals
from topdown.core.specs import matches_io_import

PURE_LINE = "  (pure / no async, error, or dynamic edges)"


class BlockXray(NamedTuple):
    """Imports, top-level function rows, class member rows, and module-level unknown edges."""

    imports: list[dict[str, object]]
    functions: list[dict[str, object]]
    members: list[dict[str, object]]
    module_unknown: list[dict[str, object]]


# [L0] X-Ray Payload For One File (legacy xray_source shape; `members` lists class methods)
def xray_payload(
    parsed: ParsedFile, *, extra_io_imports: tuple[str, ...] = ()
) -> dict[str, object]:
    imports: list[dict[str, object]] = []
    functions: list[dict[str, object]] = []
    members: list[dict[str, object]] = []
    module_unknown: list[dict[str, object]] = []
    for block in parsed.blocks:
        block_xray = _block_xray(block, extra_io_imports)
        imports.extend(block_xray.imports)
        functions.extend(block_xray.functions)
        members.extend(block_xray.members)
        module_unknown.extend(block_xray.module_unknown)
    if len(parsed.blocks) > 1 or any(block.script_kind is not None for block in parsed.blocks):
        imports.sort(key=lambda row: (int(str(row["line"])), str(row["target"])))
        module_unknown.sort(
            key=lambda row: (int(str(row["line"])), str(row["kind"]), str(row["detail"]))
        )
    return {
        "path": parsed.rel_posix_path,
        "imports": imports,
        "functions": functions,
        "members": members,
        "module_unknown_edges": module_unknown,
    }


# [L0] Human-Readable X-Ray Text For A List Of File Payloads
def format_xray_text(files: list[dict[str, object]]) -> str:
    return "\n".join(_format_file(entry) for entry in files)


# [L0] Aggregate Per-File X-Ray Counts For The Refactor Plan
def xray_summary(payload: dict[str, object]) -> dict[str, int]:
    funcs = dict_rows(payload.get("functions"))
    imports = dict_rows(payload.get("imports"))
    return {
        "is_async_count": sum(1 for row in funcs if row.get("is_async")),
        "await_count": sum(len(items(row.get("await_lines"))) for row in funcs),
        "error_site_count": sum(len(items(row.get("error_sites"))) for row in funcs),
        "unknown_edge_count": sum(len(items(row.get("unknown_edges"))) for row in funcs)
        + len(items(payload.get("module_unknown_edges"))),
        "io_import_count": sum(1 for row in imports if row.get("is_io_default")),
    }


# [L1] X-Ray One Parsed Block
def _block_xray(block: ParsedBlock, extra_io_imports: tuple[str, ...]) -> BlockXray:
    io_prefixes = block.spec.default_io_imports + extra_io_imports
    imports: list[dict[str, object]] = [
        {"line": line_no, "target": target, "is_io_default": matches_io_import(target, io_prefixes)}
        for line_no, target in block.imports
    ]
    stop_types = block.spec.function_nodes | NAMED_DEF_SCOPES
    functions = [_function_row(block, entry, stop_types) for entry in block.top_functions]
    members = [
        _function_row(block, entry, stop_types, owner=owner)
        for owner, entry in owned_members(block)
    ]
    top_keys = frozenset(
        (entry.node.start_byte, entry.node.end_byte, entry.node.type)
        for entry in block.top_functions
    )
    module_unknown = collect_scope_signals(
        block.root_node, block.source_bytes, spec=block.spec, skip_keys=top_keys
    ).unknown_edges
    return BlockXray(imports, functions, members, module_unknown)


# [L2] X-Ray Row For One Function; A Class Member Gets Its Owner-Qualified Name And `owner`
def _function_row(
    block: ParsedBlock,
    entry: FunctionEntry,
    stop_types: frozenset[str],
    owner: str | None = None,
) -> dict[str, object]:
    key: FnKey = (entry.name, entry.start_line)
    tag = block.declared_tags.get(key)
    awaits, errors, unknown = collect_scope_signals(
        entry.node, block.source_bytes, spec=block.spec, stop_types=stop_types
    )
    row: dict[str, object] = {"name": entry.name if owner is None else f"{owner}.{entry.name}"}
    if owner is not None:
        row["owner"] = owner
    row.update(
        {
            "start_line": entry.start_line,
            "end_line": entry.end_line,
            "declared_tier": f"L{tag}" if tag is not None else None,
        }
    )
    if block.script_kind is not None:
        row["script_kind"] = block.script_kind
    row.update(
        {
            "is_async": _is_async(entry),
            "await_lines": awaits,
            "error_sites": errors,
            "unknown_edges": unknown,
        }
    )
    return row


# [L3] True When A Function Carries `async`, Bare Or Inside Its Modifiers
def _is_async(entry: FunctionEntry) -> bool:
    for child in entry.node.children:
        if child.type == "async":
            return True
        if child.type == "function_modifiers" and any(mc.type == "async" for mc in child.children):
            return True
    return False


# [L1] Format One File Payload As X-Ray Text
def _format_file(entry: dict[str, object]) -> str:
    lines = [str(entry["path"])]
    imports = dict_rows(entry.get("imports"))
    if imports:
        lines.append("  Imports:")
        lines.extend(
            f"    L{imp['line']} {imp['target']}{' [io]' if imp.get('is_io_default') else ''}"
            for imp in imports
        )
    functions = dict_rows(entry.get("functions"))
    members = dict_rows(entry.get("members"))
    if functions or members:
        lines.append("  Functions:")
    clause_rows = [_format_function(fn_row) for fn_row in (*functions, *members)]
    lines.extend(text for text, _ in clause_rows)
    has_signals = any(flag for _, flag in clause_rows)
    module_unknown = dict_rows(entry.get("module_unknown_edges"))
    if module_unknown:
        has_signals = True
        lines.append("  Module unknown:")
        lines.extend(
            f"    {edge['kind']}@{edge['line']}({edge['detail']})" for edge in module_unknown
        )
    if not has_signals:
        lines.append(PURE_LINE)
    return "\n".join(lines)


# [L2] Format One Function Row, Reporting Whether It Carries Signals
def _format_function(fn_row: dict[str, object]) -> tuple[str, bool]:
    kind = fn_row.get("script_kind")
    prefix = f"[{kind}] " if isinstance(kind, str) and kind else ""
    declared = fn_row.get("declared_tier")
    badge = f"[{declared}]" if isinstance(declared, str) and declared else "[-]"
    clauses = _signal_clauses(fn_row)
    async_part = " async" if fn_row.get("is_async") else ""
    clause_part = f" {' '.join(clauses)}" if clauses else ""
    span = f"(L{fn_row['start_line']}-L{fn_row['end_line']})"
    text = f"    {prefix}{badge} {fn_row['name']} {span}{async_part}{clause_part}"
    return text, bool(fn_row.get("is_async") or clauses)


# [L3] `awaits=[..] errors=[..] unknown=[..]` Clauses That Have Content
def _signal_clauses(fn_row: dict[str, object]) -> list[str]:
    awaits = ", ".join(str(ln) for ln in items(fn_row.get("await_lines")))
    errors = ", ".join(
        f"{site['kind']}@{site['line']}" for site in dict_rows(fn_row.get("error_sites"))
    )
    unknown = ", ".join(
        f"{edge['kind']}@{edge['line']}({edge['detail']})"
        for edge in dict_rows(fn_row.get("unknown_edges"))
    )
    labelled = (("awaits", awaits), ("errors", errors), ("unknown", unknown))
    return [f"{label}=[{text}]" for label, text in labelled if text]
