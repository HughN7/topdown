"""Mechanical cross-boundary X-Ray inspector (`topdown --xray`)."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from typing import Any, NamedTuple

from engine.ast_collect import collect_block_functions, collect_member_containers, collect_top_functions
from engine.boundaries import BoundaryConfig, extract_imports, matches_io_import
from engine.coverage import CoverageStats, ScanTargets, format_coverage_summary
from engine.models import FnKey
from engine.specs import LanguageSpec, is_svelte_path, spec_for_language, spec_for_path
from engine.suppress import collect_tree_comment_lines
from engine.tier_graph import collect_module_tier_context

AWAIT_NODE_TYPES: dict[str, str] = {
    "python": "await",
    "typescript": "await_expression",
    "tsx": "await_expression",
    "javascript": "await_expression",
    "rust": "await_expression",
    "swift": "await_expression",
}

ERROR_NODE_KINDS: dict[str, dict[str, str]] = {
    "python": {
        "try_statement": "try",
        "except_clause": "except",
        "except_group_clause": "except",
        "finally_clause": "finally",
    },
    "typescript": {"try_statement": "try", "catch_clause": "catch", "finally_clause": "finally"},
    "tsx": {"try_statement": "try", "catch_clause": "catch", "finally_clause": "finally"},
    "javascript": {"try_statement": "try", "catch_clause": "catch", "finally_clause": "finally"},
    "rust": {"try_expression": "?"},
    "swift": {"do_statement": "do", "catch_block": "catch", "try_expression": "try"},
    "go": {"defer_statement": "defer"},
}

ERROR_CALL_KINDS: dict[tuple[str, str], str] = {
    ("swift", "defer"): "defer",
    ("go", "recover"): "recover",
}

DYNAMIC_CALL_NAMES: dict[str, frozenset[str]] = {
    "python": frozenset({"__import__", "importlib.import_module", "getattr"}),
}

FRAMEWORK_CALL_NAMES: dict[str, frozenset[str]] = {
    "typescript": frozenset(
        {"setTimeout", "setInterval", "requestAnimationFrame", "$effect", "$effect.pre", "onMount", "onDestroy", "addEventListener"}
    ),
    "tsx": frozenset(
        {"setTimeout", "setInterval", "requestAnimationFrame", "$effect", "$effect.pre", "onMount", "onDestroy", "addEventListener"}
    ),
    "javascript": frozenset(
        {"setTimeout", "setInterval", "requestAnimationFrame", "$effect", "$effect.pre", "onMount", "onDestroy", "addEventListener"}
    ),
    "rust": frozenset({"tokio::spawn"}),
    "swift": frozenset({"Task", "Task.detached"}),
}

JS_TS_LANGS = frozenset({"typescript", "tsx", "javascript"})
JS_FRAMEWORK_SUFFIXES = (".setTimeout", ".setInterval", ".requestAnimationFrame", ".addEventListener", ".on")
NAMED_DEF_SCOPES = frozenset(
    {"class_definition", "class_declaration", "struct_item", "impl_item", "enum_item", "mod_item", "protocol_declaration"}
)


class XraySignals(NamedTuple):
    """Extracted await lines, error sites, and unknown edges for one AST scope."""

    await_lines: list[int]
    error_sites: list[dict[str, object]]
    unknown_edges: list[dict[str, object]]


# [L0]
def run_engine_xray(
    targets: ScanTargets,
    boundary_cfg: BoundaryConfig | None,
    *,
    coverage: CoverageStats,
    as_json: bool,
    changed_filter: str | None = None,
) -> int:
    from engine.svelte import SvelteParseError

    extra_io = boundary_cfg.extra_io_imports if boundary_cfg is not None else ()
    files_payload: list[dict[str, object]] = []
    for file_path in targets.files:
        try:
            source_text = file_path.read_text(encoding="utf-8")
            files_payload.append(xray_source(source_text, str(file_path), extra_io_imports=extra_io))
        except (OSError, UnicodeDecodeError) as exc:
            print(f"Error reading {file_path}: {exc}", file=sys.stderr)
            return 2
        except SvelteParseError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"Engine error on {file_path}: {exc}", file=sys.stderr)
            return 2
    if as_json:
        envelope: dict[str, object] = {"backend": "tree-sitter", "coverage": asdict(coverage)}
        if changed_filter is not None:
            envelope["changed_filter"] = changed_filter
        envelope["files"] = files_payload
        print(json.dumps(envelope, indent=2))
        return 0
    text_output = format_engine_xray_text(files_payload)
    if text_output:
        print(text_output)
    print(format_coverage_summary(coverage, changed_filter=changed_filter), file=sys.stderr)
    return 0


# [L1]
def xray_source(
    source: str,
    file_path: str,
    *,
    extra_io_imports: tuple[str, ...] = (),
) -> dict[str, object]:
    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        if spec is None:
            return {"path": file_path, "imports": [], "functions": [], "module_unknown_edges": []}
        return _xray_with_spec(source, file_path, spec=spec, extra_io_imports=extra_io_imports)
    from engine.svelte import extract_svelte_scripts

    imports: list[dict[str, Any]] = []
    functions: list[dict[str, Any]] = []
    module_unknown_edges: list[dict[str, Any]] = []
    for block in extract_svelte_scripts(source, file_path):
        block_spec = spec_for_language(block.lang)
        if block_spec is None:
            continue
        block_xray = _xray_with_spec(
            block.padded_source,
            file_path,
            spec=block_spec,
            extra_io_imports=extra_io_imports,
            script_kind=block.kind,
        )
        imports.extend(block_xray["imports"])
        functions.extend(block_xray["functions"])
        module_unknown_edges.extend(block_xray["module_unknown_edges"])
    return {
        "path": file_path,
        "imports": sorted(imports, key=lambda entry: (int(entry["line"]), str(entry["target"]))),
        "functions": functions,
        "module_unknown_edges": sorted(
            module_unknown_edges,
            key=lambda entry: (int(entry["line"]), str(entry["kind"]), str(entry["detail"])),
        ),
    }


# [L2]
def _xray_with_spec(
    source: str,
    file_path: str,
    *,
    spec: LanguageSpec,
    extra_io_imports: tuple[str, ...],
    script_kind: str | None = None,
) -> dict[str, Any]:
    from tree_sitter_language_pack import get_parser

    parser = get_parser(spec.name)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    io_prefixes = spec.default_io_imports + extra_io_imports
    import_entries = [
        {"line": line_no, "target": target, "is_io_default": matches_io_import(target, io_prefixes)}
        for line_no, target in extract_imports(tree.root_node, source_bytes, spec)
    ]
    line_comment_lines, comment_lines = collect_tree_comment_lines(tree.root_node, source_bytes, spec)
    top_functions = collect_top_functions(tree.root_node, source_bytes, spec)
    member_functions = [
        fn_entry
        for children in collect_member_containers(tree.root_node, spec)
        for fn_entry in collect_block_functions(children, source_bytes, spec=spec)
    ]
    extra_ends = [entry.end_line for entry in member_functions] + [
        anchor.end_line for entry in member_functions for anchor in entry.overload_anchors
    ]
    _, declared_tags, _, _ = collect_module_tier_context(
        top_functions,
        source_bytes,
        file_path,
        spec=spec,
        comment_sets=(line_comment_lines, comment_lines),
        extra_end_lines=extra_ends,
    )
    stop_types = spec.function_nodes | NAMED_DEF_SCOPES
    fn_entries: list[dict[str, object]] = []
    for entry in top_functions:
        fn_key: FnKey = (entry.name, entry.start_line)
        tag_val = declared_tags.get(fn_key)
        await_lines, error_sites, unknown_edges = collect_scope_signals(
            entry.node, source_bytes, spec=spec, stop_types=stop_types
        )
        fn_row: dict[str, object] = {
            "name": entry.name,
            "start_line": entry.start_line,
            "end_line": entry.end_line,
            "declared_tier": f"L{tag_val}" if tag_val is not None else None,
        }
        if script_kind is not None:
            fn_row["script_kind"] = script_kind
        is_async = any(
            ch.type == "async" or (ch.type == "function_modifiers" and any(mc.type == "async" for mc in ch.children))
            for ch in entry.node.children
        )
        fn_row.update({
            "is_async": is_async,
            "await_lines": await_lines,
            "error_sites": error_sites,
            "unknown_edges": unknown_edges,
        })
        fn_entries.append(fn_row)
    top_fn_keys = frozenset((entry.node.start_byte, entry.node.end_byte, entry.node.type) for entry in top_functions)
    _, _, module_unknown_edges = collect_scope_signals(
        tree.root_node, source_bytes, spec=spec, skip_keys=top_fn_keys
    )
    return {
        "path": file_path,
        "imports": import_entries,
        "functions": fn_entries,
        "module_unknown_edges": module_unknown_edges,
    }


# [L3]
def collect_scope_signals(
    root_node: Any,
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    stop_types: frozenset[str] = frozenset(),
    skip_keys: frozenset[tuple[int, int, str]] = frozenset(),
) -> XraySignals:
    await_type = AWAIT_NODE_TYPES.get(spec.name, "")
    error_map = ERROR_NODE_KINDS.get(spec.name, {})
    dynamic_names = DYNAMIC_CALL_NAMES.get(spec.name, frozenset())
    framework_names = FRAMEWORK_CALL_NAMES.get(spec.name, frozenset())
    is_js_ts = spec.name in JS_TS_LANGS
    await_lines: set[int] = set()
    error_sites: list[dict[str, Any]] = []
    unknown_edges: list[dict[str, Any]] = []
    stack: list[Any] = [root_node]
    while stack:
        node = stack.pop()
        node_key = (node.start_byte, node.end_byte, node.type)
        if node is not root_node and (node.type in stop_types or node_key in skip_keys):
            continue
        stack.extend(reversed(node.named_children))
        line_no = int(node.start_point[0]) + 1
        if await_type and node.type == await_type:
            await_lines.add(line_no)
            continue
        if (err_kind := error_map.get(node.type)) is not None:
            error_sites.append({"line": line_no, "kind": err_kind})
            continue
        if spec.name == "go" and node.type == "go_statement":
            unknown_edges.append({"line": line_no, "kind": "concurrent-spawn", "detail": "go routine"})
            continue
        if node.type not in spec.call_nodes:
            continue
        callee_node = node.child_by_field_name("function") or (node.named_children[0] if node.named_children else None)
        if callee_node is None:
            continue
        callee_text = " ".join(
            source_bytes[callee_node.start_byte : callee_node.end_byte].decode("utf-8", errors="replace").split()
        )
        if is_js_ts and callee_node.type == "import":
            unknown_edges.append({"line": line_no, "kind": "dynamic-edge", "detail": "import"})
        elif is_js_ts and callee_node.type == "subscript_expression":
            unknown_edges.append({"line": line_no, "kind": "dynamic-edge", "detail": callee_text})
        elif (call_err_kind := ERROR_CALL_KINDS.get((spec.name, callee_text))) is not None:
            error_sites.append({"line": line_no, "kind": call_err_kind})
        elif callee_text in dynamic_names:
            unknown_edges.append({"line": line_no, "kind": "dynamic-edge", "detail": callee_text})
        elif callee_text in framework_names or (is_js_ts and callee_text.endswith(JS_FRAMEWORK_SUFFIXES)):
            unknown_edges.append({"line": line_no, "kind": "framework-or-timer-edge", "detail": callee_text})
    return XraySignals(
        sorted(await_lines),
        sorted(error_sites, key=lambda site: (int(site["line"]), str(site["kind"]))),
        sorted(unknown_edges, key=lambda edge: (int(edge["line"]), str(edge["kind"]), str(edge["detail"]))),
    )


# [L3]
def format_engine_xray_text(files: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for file_entry in files:
        lines = [str(file_entry["path"])]
        imports = [row for row in (file_entry.get("imports") or ()) if isinstance(row, dict)]
        if imports:
            lines.append("  Imports:")
            lines.extend(
                f"    L{imp['line']} {imp['target']}{' [io]' if imp.get('is_io_default') else ''}"
                for imp in imports
            )
        functions = [row for row in (file_entry.get("functions") or ()) if isinstance(row, dict)]
        has_signals = False
        if functions:
            lines.append("  Functions:")
        for fn_entry in functions:
            script_kind = fn_entry.get("script_kind")
            scope_prefix = f"[{script_kind}] " if isinstance(script_kind, str) and script_kind else ""
            declared = fn_entry.get("declared_tier")
            tier_badge = f"[{declared}]" if isinstance(declared, str) and declared else "[-]"
            async_part = " async" if fn_entry.get("is_async") else ""
            awaits_text = ", ".join(str(ln) for ln in (fn_entry.get("await_lines") or ()))
            err_text = ", ".join(f"{site['kind']}@{site['line']}" for site in (fn_entry.get("error_sites") or ()))
            unk_text = ", ".join(
                f"{edge['kind']}@{edge['line']}({edge['detail']})" for edge in (fn_entry.get("unknown_edges") or ())
            )
            clauses = [
                part
                for part in (
                    f"awaits=[{awaits_text}]" if awaits_text else "",
                    f"errors=[{err_text}]" if err_text else "",
                    f"unknown=[{unk_text}]" if unk_text else "",
                )
                if part
            ]
            has_signals = has_signals or bool(fn_entry.get("is_async") or clauses)
            clause_part = f" {' '.join(clauses)}" if clauses else ""
            span = f"(L{fn_entry['start_line']}-L{fn_entry['end_line']})"
            lines.append(f"    {scope_prefix}{tier_badge} {fn_entry['name']} {span}{async_part}{clause_part}")
        module_unknown = [row for row in (file_entry.get("module_unknown_edges") or ()) if isinstance(row, dict)]
        if module_unknown:
            has_signals = True
            lines.append("  Module unknown:")
            lines.extend(f"    {edge['kind']}@{edge['line']}({edge['detail']})" for edge in module_unknown)
        if not has_signals:
            lines.append("  (pure / no async, error, or dynamic edges)")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)
