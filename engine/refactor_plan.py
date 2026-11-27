"""Local-import dependency DAG, Tarjan SCC cycles, and `topdown --refactor-plan`."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, NamedTuple

from tree_sitter_language_pack import get_parser

from engine.analyzer import analyze_source
from engine.baseline import BaselineCounts, filter_with_baseline, normalize_baseline_path, resolve_baseline_root
from engine.boundaries import BoundaryConfig, check_file_boundaries, extract_imports
from engine.coverage import CoverageStats, ScanTargets, collect_supported_files, format_coverage_summary
from engine.debt_checks import collect_file_cc_hotspots
from engine.git_diff import filter_targets_to_changed, resolve_changed_paths
from engine.specs import is_svelte_path, spec_for_language, spec_for_path
from engine.surface import collect_file_surface
from engine.svelte import SvelteParseError, extract_svelte_scripts
from engine.verify_discovery import discover_dead_code_commands
from engine.xray import xray_source

TS_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".svelte")
JS_TO_TS_SWAP = {".js": (".ts", ".tsx"), ".jsx": (".tsx", ".ts"), ".mjs": (".ts",), ".cjs": (".ts",)}
GO_MOD_PATTERN = re.compile(r'^\s*module\s+"?([^\s"]+)"?', re.MULTILINE)
ImportResolver = Callable[[str, Path, "LocalResolverContext"], tuple[Path, ...]]


class TarjanResult(NamedTuple):
    """Strongly connected components, leaf-first phases, and deterministic cycle IDs."""

    sccs: list[tuple[Path, ...]]
    phases: dict[Path, int]
    cycle_ids: dict[Path, str | None]


@dataclass
class TarjanFrame:
    """Iterative DFS frame for one visited node."""

    node: Path
    neighbor_idx: int = 0


@dataclass
class TarjanState:
    """Mutable working state for iterative Tarjan SCC traversal."""

    indices: dict[Path, int]
    lowlink: dict[Path, int]
    on_stack: set[Path]
    tarjan_stack: list[Path]
    call_stack: list[TarjanFrame]
    raw_sccs: list[tuple[Path, ...]]
    next_index: int = 0


class LocalResolverContext(NamedTuple):
    """Precomputed workspace lookup maps for resolving intra-repo local imports."""

    canonical_map: dict[Path, Path]
    scan_root: Path
    config_root: Path | None
    go_modules: dict[Path, tuple[str, Path]]
    go_dir_files: dict[Path, tuple[Path, ...]]
    rust_crates: tuple[Path, ...]
    swift_dirs: dict[str, tuple[Path, ...]]
    svelte_lib_roots: tuple[Path, ...]


class NodeGraphMeta(NamedTuple):
    """Precomputed DAG phase, cycle ID, and dependency lists for a single file."""

    phase: int
    cycle_id: str | None
    deps: tuple[Path, ...]
    dependents: tuple[Path, ...]


class NodeAnalysisResult(NamedTuple):
    """Per-file structural, X-Ray, complexity, surface, and baseline summary."""

    node: dict[str, object] | None
    suppressed: int
    error: str | None


class RustSearchRoot(NamedTuple):
    """Base directory and relative module path segments for Rust import lookup."""

    base_dir: Path
    segments: tuple[str, ...]


# [L0] Run CLI Refactor Plan
def run_engine_refactor_plan(
    raw_paths: tuple[str, ...],
    boundary_cfg: BoundaryConfig | None,
    *,
    first_target: Path,
    as_json: bool = False,
    changed_ref: str | None = None,
    baseline_counts: BaselineCounts | None = None,
) -> int:
    """Execute `topdown --refactor-plan` across full scan targets before `--changed` filtering."""
    exclude_dirs = boundary_cfg.exclude_dirs if boundary_cfg is not None else ()
    exclude_root = boundary_cfg.root_dir if boundary_cfg is not None else None
    full_targets, file_error = collect_supported_files(
        raw_paths, exclude_dirs=exclude_dirs, exclude_root=exclude_root
    )
    if file_error is not None:
        print(file_error, file=sys.stderr)
        return 2
    visible_files: frozenset[Path] | None = None
    active_targets = full_targets
    if changed_ref is not None:
        changed_paths, git_error = resolve_changed_paths(first_target, changed_ref)
        if git_error is not None or changed_paths is None:
            print(git_error or "Failed to resolve git changed paths.", file=sys.stderr)
            return 2
        active_targets = filter_targets_to_changed(full_targets, changed_paths)
        visible_files = frozenset(path_obj.resolve() for path_obj in active_targets.files)
    coverage = CoverageStats(
        files_checked=len(active_targets.files),
        files_partial=active_targets.partial_files,
        partial_scopes=active_targets.partial_scopes,
        files_excluded=active_targets.excluded_count,
        files_unsupported=active_targets.unsupported_files,
        unsupported_extensions=active_targets.unsupported_extensions,
    )
    scan_root = resolve_baseline_root(first_target, boundary_cfg)
    plan_payload, plan_error = build_refactor_plan(
        full_targets,
        visible_files=visible_files,
        scan_root=scan_root,
        boundary_cfg=boundary_cfg,
        baseline_counts=baseline_counts,
        coverage=coverage,
        changed_filter=changed_ref,
    )
    if plan_error is not None or plan_payload is None:
        print(plan_error or "Failed to build refactor plan.", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(plan_payload, indent=2))
        return 0
    print(format_refactor_plan_text(plan_payload))
    summary = plan_payload["summary"]
    total_violations = int(summary["total_violations"]) if isinstance(summary, dict) else 0
    suppressed = plan_payload.get("baseline_suppressed")
    suppressed_int = int(suppressed) if isinstance(suppressed, int) else None
    print(
        format_coverage_summary(
            coverage,
            violation_count=total_violations,
            changed_filter=changed_ref,
            baseline_suppressed=suppressed_int,
        ),
        file=sys.stderr,
    )
    return 0


# topdown-ignore(CANON-03/arity, reason="matches Wave 5 build_refactor_plan API contract")
# [L1] Build Refactor Plan Payload
def build_refactor_plan(
    full_targets: ScanTargets,
    *,
    visible_files: frozenset[Path] | None,
    scan_root: Path,
    boundary_cfg: BoundaryConfig | None,
    baseline_counts: BaselineCounts | None = None,
    coverage: CoverageStats,
    changed_filter: str | None = None,
) -> tuple[dict[str, object] | None, str | None]:
    """Build local-import DAG, Tarjan SCC phases, and annotated refactor queue."""
    try:
        deps = build_local_import_graph(full_targets.files, scan_root, boundary_cfg)
    except (OSError, UnicodeDecodeError, SvelteParseError) as exc:
        return None, str(exc) if isinstance(exc, SvelteParseError) else f"Error reading source file: {exc}"
    sccs, phases, cycle_ids = compute_tarjan_sccs(full_targets.files, deps)
    dependents_map: dict[Path, list[Path]] = {file_path: [] for file_path in full_targets.files}
    for src_path, dep_path in (
        (src, dep) for src, targets in deps.items() for dep in targets if dep in dependents_map
    ):
        dependents_map[dep_path].append(src_path)
    normalized_visible = frozenset(path_obj.resolve() for path_obj in visible_files) if visible_files is not None else None
    queue: list[dict[str, object]] = []
    total_suppressed = 0
    for file_path in full_targets.files:
        if normalized_visible is not None and file_path.resolve() not in normalized_visible:
            continue
        meta = NodeGraphMeta(
            phases[file_path], cycle_ids[file_path], tuple(deps.get(file_path, ())), tuple(dependents_map.get(file_path, ()))
        )
        node_res = analyze_plan_node(
            file_path, scan_root=scan_root, boundary_cfg=boundary_cfg, baseline_counts=baseline_counts, graph_meta=meta
        )
        if node_res.error is not None or node_res.node is None:
            return None, node_res.error
        total_suppressed += node_res.suppressed
        queue.append(node_res.node)
    queue.sort(
        key=lambda row: (
            int(row["phase"]),
            -int(bool(row["in_cycle"])),
            -int(row["violations_count"]),
            -float(row["complexity_mass"]),
            str(row["path"]),
        )
    )
    cycles_payload = [
        {"id": str(cycle_ids[group[0]]), "files": sorted(normalize_baseline_path(str(member), scan_root) for member in group)}
        for group in sccs
        if len(group) > 1 and (normalized_visible is None or any(member.resolve() in normalized_visible for member in group))
    ]
    payload: dict[str, object] = {
        "backend": "tree-sitter",
        "coverage": asdict(coverage),
        **({"baseline_suppressed": total_suppressed} if baseline_counts is not None else {}),
        **({"changed_filter": changed_filter} if changed_filter is not None else {}),
        "summary": {
            "files": len(queue),
            "phases": len({int(row["phase"]) for row in queue}),
            "cycles": len(cycles_payload),
            "total_violations": sum(int(row["violations_count"]) for row in queue),
            "cc_hotspots": sum(len(row["cc_hotspots"]) for row in queue if isinstance(row["cc_hotspots"], list)),
        },
        "cycles": cycles_payload,
        "suggested_dead_code_commands": list(discover_dead_code_commands(scan_root)),
        "queue": queue,
    }
    return payload, None


# [L2] Build Intra-Repo Local Import Graph
def build_local_import_graph(
    scanned_files: tuple[Path, ...],
    scan_root: Path,
    boundary_cfg: BoundaryConfig | None,
) -> dict[Path, tuple[Path, ...]]:
    """Extract and resolve intra-repository local import edges across all supported languages."""
    resolver_ctx = build_resolver_context(scanned_files, scan_root, boundary_cfg)
    resolvers: dict[str, ImportResolver] = {
        "python": resolve_python_import,
        "typescript": resolve_ts_import,
        "tsx": resolve_ts_import,
        "javascript": resolve_ts_import,
        "rust": resolve_rust_import,
        "go": resolve_go_import,
        "swift": resolve_swift_import,
    }
    graph: dict[Path, tuple[Path, ...]] = {}
    for file_path in scanned_files:
        source_text = file_path.read_text(encoding="utf-8")
        resolved_self = file_path.resolve()
        deps_set: set[Path] = set()
        for lang_name, token in collect_file_import_tokens(source_text, file_path):
            resolver = resolvers.get(lang_name)
            matches = resolver(token, file_path, resolver_ctx) if resolver is not None else ()
            deps_set.update(target for target in matches if target.resolve() != resolved_self)
        graph[file_path] = tuple(sorted(deps_set, key=lambda path_obj: path_obj.as_posix()))
    return graph


# [L2] Compute Iterative Tarjan SCCs And Phases
def compute_tarjan_sccs(
    nodes: tuple[Path, ...],
    deps: dict[Path, tuple[Path, ...]],
) -> TarjanResult:
    """Run iterative Tarjan SCC detection and assign leaf-first refactor phases."""
    node_set = frozenset(nodes)
    ordered_nodes = tuple(sorted(nodes, key=lambda path_obj: path_obj.as_posix()))
    filtered_deps = {
        node: tuple(dep for dep in deps.get(node, ()) if dep in node_set and dep != node)
        for node in ordered_nodes
    }
    state = TarjanState(indices={}, lowlink={}, on_stack=set(), tarjan_stack=[], call_stack=[], raw_sccs=[])
    for start_node in ordered_nodes:
        if start_node in state.indices:
            continue
        state.indices[start_node] = state.next_index
        state.lowlink[start_node] = state.next_index
        state.next_index += 1
        state.tarjan_stack.append(start_node)
        state.on_stack.add(start_node)
        state.call_stack.append(TarjanFrame(start_node))
        while state.call_stack:
            advance_tarjan_frame(filtered_deps, state)
    sccs = sorted(state.raw_sccs, key=lambda group: tuple(member.as_posix() for member in group))
    cycle_ids: dict[Path, str | None] = {node: None for node in nodes}
    cycle_counter = 0
    for group in sccs:
        if len(group) <= 1:
            continue
        cycle_counter += 1
        cycle_label = f"cycle-{cycle_counter}"
        for member in group:
            cycle_ids[member] = cycle_label
    phases = assign_scc_phases(sccs, filtered_deps)
    return TarjanResult(sccs=sccs, phases=phases, cycle_ids=cycle_ids)


# [L2] Analyze One Refactor Queue Node
def analyze_plan_node(
    file_path: Path,
    *,
    scan_root: Path,
    boundary_cfg: BoundaryConfig | None,
    baseline_counts: BaselineCounts | None,
    graph_meta: NodeGraphMeta,
) -> NodeAnalysisResult:
    """Run AST, boundary, baseline, X-Ray, complexity, and surface checks for one file."""
    try:
        source_text = file_path.read_text(encoding="utf-8")
        require_tier_tags = boundary_cfg.require_tier_tags if boundary_cfg is not None else True
        has_boundaries = boundary_cfg is not None and (bool(boundary_cfg.pure_dirs) or boundary_cfg.exhaustive_dirs)
        file_violations = analyze_source(source_text, str(file_path), require_tier_tags=require_tier_tags)
        if has_boundaries and boundary_cfg is not None:
            file_violations.extend(check_file_boundaries(source_text, file_path, boundary_cfg))
        suppressed = 0
        if baseline_counts is not None:
            filtered = filter_with_baseline(file_violations, baseline_counts, scan_root)
            file_violations = filtered.remaining
            suppressed = filtered.suppressed_count
        extra_io = boundary_cfg.extra_io_imports if boundary_cfg is not None else ()
        xray_data = xray_source(source_text, str(file_path), extra_io_imports=extra_io)
        hotspots, complexity_mass = collect_file_cc_hotspots(source_text, str(file_path))
        surface = collect_file_surface(source_text, file_path, boundary_cfg)
    except (OSError, UnicodeDecodeError) as exc:
        return NodeAnalysisResult(None, 0, f"Error reading {file_path}: {exc}")
    except SvelteParseError as exc:
        return NodeAnalysisResult(None, 0, str(exc))
    except Exception as exc:
        return NodeAnalysisResult(None, 0, f"Engine error on {file_path}: {exc}")

    by_rule: dict[str, int] = {}
    for entry in file_violations:
        by_rule[entry.rule] = by_rule.get(entry.rule, 0) + 1
    xray_funcs = [fn_row for fn_row in (xray_data.get("functions") or ()) if isinstance(fn_row, dict)]
    xray_imports = [imp_row for imp_row in (xray_data.get("imports") or ()) if isinstance(imp_row, dict)]
    mod_unknown = xray_data.get("module_unknown_edges") or ()
    xray_summary = {
        "is_async_count": sum(1 for fn_row in xray_funcs if fn_row.get("is_async")),
        "await_count": sum(len(fn_row.get("await_lines") or ()) for fn_row in xray_funcs if isinstance(fn_row.get("await_lines"), list)),
        "error_site_count": sum(len(fn_row.get("error_sites") or ()) for fn_row in xray_funcs if isinstance(fn_row.get("error_sites"), list)),
        "unknown_edge_count": sum(
            len(fn_row.get("unknown_edges") or ()) for fn_row in xray_funcs if isinstance(fn_row.get("unknown_edges"), list)
        )
        + (len(mod_unknown) if isinstance(mod_unknown, list) else 0),
        "io_import_count": sum(1 for imp_row in xray_imports if imp_row.get("is_io_default")),
    }
    requires_exec = (
        surface.has_l0_tag_or_entry or surface.has_io_import or surface.is_ui_file or surface.in_shell_dir
    )
    node_dict: dict[str, object] = {
        "path": normalize_baseline_path(str(file_path), scan_root),
        "phase": graph_meta.phase,
        "in_cycle": graph_meta.cycle_id is not None,
        "cycle_id": graph_meta.cycle_id,
        "local_deps": sorted(normalize_baseline_path(str(dep), scan_root) for dep in graph_meta.deps),
        "local_dependents": sorted(normalize_baseline_path(str(dep), scan_root) for dep in graph_meta.dependents),
        "violations_count": len(file_violations),
        "violations_by_rule": {key: by_rule[key] for key in sorted(by_rule)},
        "xray_summary": xray_summary,
        "cc_hotspots": [
            {"name": spot.name, "line": spot.line, "cc": spot.cc, "sloc": spot.sloc, "mass": spot.mass}
            for spot in hotspots
        ],
        "complexity_mass": complexity_mass,
        "verification_surface": "executable-required" if requires_exec else "pure",
    }
    return NodeAnalysisResult(node_dict, suppressed, None)


# [L3] Format Human-Readable Refactor Plan
def format_refactor_plan_text(plan_payload: dict[str, object]) -> str:
    """Render Cycles, Phase-grouped refactor queue, and Phase 3 dead-code verification footer."""
    lines: list[str] = []
    cycles = [entry for entry in (plan_payload.get("cycles") or ()) if isinstance(entry, dict)]
    if cycles:
        lines.append("Cycles:")
        for cycle_row in cycles:
            files_list = ", ".join(str(path_str) for path_str in (cycle_row.get("files") or ()))
            lines.append(f"  {cycle_row['id']}: {files_list}")
    queue = [entry for entry in (plan_payload.get("queue") or ()) if isinstance(entry, dict)]
    current_phase: int | None = None
    for row in queue:
        row_phase = int(row["phase"])
        if current_phase != row_phase:
            current_phase = row_phase
            lines.append(f"[Phase {row_phase}]")
        deps_text = ", ".join(str(dep) for dep in (row.get("local_deps") or ()))
        hotspots_list = row.get("cc_hotspots")
        hotspot_count = len(hotspots_list) if isinstance(hotspots_list, list) else 0
        lines.append(
            f"  [{row['verification_surface']}] {row['path']} — "
            f"{row['violations_count']} violations, {hotspot_count} hotspots, deps=[{deps_text}]"
        )
    if not queue:
        lines.append("(no files in refactor queue)")
    dead_cmds = [str(cmd) for cmd in (plan_payload.get("suggested_dead_code_commands") or ())]
    if dead_cmds:
        lines.append("Phase 3 Dead-Code Verify:")
        lines.extend(f"  {cmd}" for cmd in dead_cmds)
    else:
        lines.append("Phase 3 Dead-Code Verify: none discovered")
    return "\n".join(lines)


# [L3] Build Workspace Resolver Context
def build_resolver_context(
    scanned_files: tuple[Path, ...],
    scan_root: Path,
    boundary_cfg: BoundaryConfig | None,
) -> LocalResolverContext:
    """Index canonical scanned paths, Go modules, Rust crate roots, Swift dirs, and Svelte $lib."""
    canonical_map = {file_path.resolve(): file_path for file_path in scanned_files}
    resolved_scan = scan_root.resolve()
    config_root = boundary_cfg.root_dir.resolve() if boundary_cfg is not None else None
    go_modules: dict[Path, tuple[str, Path]] = {}
    go_dir_lists: dict[Path, list[Path]] = {}
    rust_crate_set: set[Path] = set()
    swift_dir_lists: dict[str, list[Path]] = {}
    svelte_roots_set: set[Path] = {
        (base_root / "src" / "lib").resolve()
        for base_root in (resolved_scan, config_root)
        if base_root is not None and (base_root / "src" / "lib").is_dir()
    }
    for file_path in scanned_files:
        resolved = file_path.resolve()
        suffix = resolved.suffix.lower()
        if suffix == ".go" and not resolved.name.endswith("_test.go"):
            go_dir_lists.setdefault(resolved.parent, []).append(file_path)
        elif suffix == ".swift":
            swift_dir_lists.setdefault(resolved.parent.name, []).append(file_path)
        elif suffix in {".svelte", ".ts", ".tsx", ".js", ".jsx"}:
            svelte_roots_set.update(
                (anc / "src" / "lib").resolve()
                for anc in (resolved.parent, *resolved.parent.parents)
                if (anc / "src" / "lib").is_dir()
            )
    for resolved in (file_path.resolve() for file_path in scanned_files if file_path.suffix.lower() == ".go"):
        go_mod = next(((anc / "go.mod") for anc in (resolved.parent, *resolved.parent.parents) if (anc / "go.mod").is_file()), None)
        mod_match = GO_MOD_PATTERN.search(go_mod.read_text(encoding="utf-8", errors="replace")) if go_mod is not None else None
        if go_mod is not None and mod_match is not None:
            go_modules[resolved.parent] = (mod_match.group(1), go_mod.parent.resolve())
    for resolved in (file_path.resolve() for file_path in scanned_files if file_path.suffix.lower() == ".rs"):
        rust_crate_set.update(
            anc
            for anc in (resolved.parent, *resolved.parent.parents)
            if (anc / "lib.rs").is_file() or (anc / "main.rs").is_file()
        )
        cargo_src = next(
            ((anc / "src").resolve() for anc in (resolved.parent, *resolved.parent.parents) if (anc / "Cargo.toml").is_file() and (anc / "src").is_dir()),
            None,
        )
        if cargo_src is not None:
            rust_crate_set.add(cargo_src)
    return LocalResolverContext(
        canonical_map=canonical_map,
        scan_root=resolved_scan,
        config_root=config_root,
        go_modules=go_modules,
        go_dir_files={dir_path: tuple(paths) for dir_path, paths in go_dir_lists.items()},
        rust_crates=tuple(sorted(rust_crate_set, key=lambda path_obj: path_obj.as_posix())),
        swift_dirs={name: tuple(paths) for name, paths in swift_dir_lists.items()},
        svelte_lib_roots=tuple(sorted(svelte_roots_set, key=lambda path_obj: path_obj.as_posix())),
    )


# [L3] Collect Raw Import Tokens For One File
def collect_file_import_tokens(source_text: str, file_path: Path) -> list[tuple[str, str]]:
    """Extract `(language, import_target)` tuples including Python from-imports and Rust `mod` items."""
    tokens: list[tuple[str, str]] = []
    if is_svelte_path(file_path):
        script_blocks = [
            (block, spec)
            for block in extract_svelte_scripts(source_text, str(file_path))
            if (spec := spec_for_language(block.lang)) is not None
        ]
        for block, block_spec in script_blocks:
            block_bytes = block.padded_source.encode("utf-8")
            tree = get_parser(block_spec.name).parse(block_bytes)
            tokens.extend((block_spec.name, target) for _, target in extract_imports(tree.root_node, block_bytes, block_spec))
        return tokens
    spec = spec_for_path(file_path)
    if spec is None:
        return tokens
    source_bytes = source_text.encode("utf-8")
    tree = get_parser(spec.name).parse(source_bytes)
    tokens.extend((spec.name, target) for _, target in extract_imports(tree.root_node, source_bytes, spec))
    if spec.name == "rust":
        unbodied_mods = [
            child.child_by_field_name("name")
            for child in tree.root_node.named_children
            if child.type == "mod_item" and child.child_by_field_name("body") is None
        ]
        tokens.extend(
            ("rust", f"mod:{source_bytes[name_node.start_byte : name_node.end_byte].decode('utf-8', errors='replace')}")
            for name_node in unbodied_mods
            if name_node is not None
        )
        return tokens
    if spec.name != "python":
        return tokens
    from_nodes: list[object] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type == "import_from_statement":
            from_nodes.append(node)
        else:
            stack.extend(node.named_children)
    for stmt in from_nodes:
        mod_node = stmt.child_by_field_name("module_name")  # type: ignore[attr-defined]
        if mod_node is None:
            continue
        mod_text = source_bytes[mod_node.start_byte : mod_node.end_byte].decode("utf-8", errors="replace").strip()
        joiner = "" if mod_text.endswith(".") else "."
        name_nodes = [
            child.child_by_field_name("name") if child.type == "aliased_import" else child
            for idx, child in enumerate(stmt.children)  # type: ignore[attr-defined]
            if stmt.field_name_for_child(idx) == "name"  # type: ignore[attr-defined]
        ]
        tokens.extend(
            ("python", f"{mod_text}{joiner}{sym}")
            for target_node in name_nodes
            if target_node is not None
            and (sym := source_bytes[target_node.start_byte : target_node.end_byte].decode("utf-8", errors="replace").strip())
            and sym != "*"
        )
    return tokens


# [L3] Resolve Python Local Import
def resolve_python_import(
    token: str,
    file_path: Path,
    ctx: LocalResolverContext,
) -> tuple[Path, ...]:
    """Resolve Python relative and dotted module imports against scanned workspace files."""
    resolved_file = file_path.resolve()
    stripped = token.lstrip(".")
    dot_count = len(token) - len(stripped)
    candidates: list[Path] = []
    if dot_count > 0:
        base_dir = resolved_file.parent
        for _ in range(dot_count - 1):
            base_dir = base_dir.parent
        rel_parts = [part for part in stripped.split(".") if part]
        target_base = base_dir.joinpath(*rel_parts) if rel_parts else base_dir
        candidates.extend((target_base.parent / f"{target_base.name}.py", target_base / "__init__.py"))
    else:
        rel_parts = [part for part in token.split(".") if part]
        if not rel_parts:
            return ()
        pkg_root = resolved_file.parent
        while (pkg_root / "__init__.py").is_file():
            pkg_root = pkg_root.parent
        roots = list(dict.fromkeys([root_dir for root_dir in (ctx.scan_root, ctx.config_root, pkg_root) if root_dir is not None]))
        for root_dir in roots:
            mod_path = root_dir.joinpath(*rel_parts)
            candidates.extend((mod_path.parent / f"{mod_path.name}.py", mod_path / "__init__.py"))
    for candidate in candidates:
        matched = ctx.canonical_map.get(candidate.resolve())
        if matched is not None:
            return (matched,)
    return ()


# [L3] Resolve TS/JS/Svelte Local Import
def resolve_ts_import(
    token: str,
    file_path: Path,
    ctx: LocalResolverContext,
) -> tuple[Path, ...]:
    """Resolve relative `./`/`../` and SvelteKit `$lib/` imports to scanned files."""
    resolved_file = file_path.resolve()
    bases: list[Path] = []
    if token.startswith("./") or token.startswith("../") or token in {".", ".."}:
        bases.append((resolved_file.parent / token).resolve())
    elif token.startswith("$lib/"):
        sub_path = token[len("$lib/") :]
        bases.extend((lib_root / sub_path).resolve() for lib_root in ctx.svelte_lib_roots)
    else:
        return ()
    candidates: list[Path] = []
    for base_path in bases:
        candidates.append(base_path)
        swap_exts = JS_TO_TS_SWAP.get(base_path.suffix.lower(), ())
        if swap_exts:
            stem_str = str(base_path)[: -len(base_path.suffix)]
            candidates.extend(Path(f"{stem_str}{ext}") for ext in swap_exts)
        candidates.extend(Path(f"{base_path}{ext}") for ext in TS_JS_EXTENSIONS)
        candidates.extend(base_path / f"index{ext}" for ext in TS_JS_EXTENSIONS)
    for candidate in candidates:
        matched = ctx.canonical_map.get(candidate.resolve())
        if matched is not None:
            return (matched,)
    return ()


# [L3] Resolve Rust Local Import
def resolve_rust_import(
    token: str,
    file_path: Path,
    ctx: LocalResolverContext,
) -> tuple[Path, ...]:
    """Resolve Rust `mod`, `crate::`, `self::`, and `super::` imports to scanned `.rs` files."""
    resolved_file = file_path.resolve()
    stem = resolved_file.stem
    mod_base = resolved_file.parent if stem in {"lib", "main", "mod"} else resolved_file.parent / stem
    search_roots: list[RustSearchRoot] = []
    if token.startswith("mod:"):
        search_roots.append(RustSearchRoot(mod_base, (token[4:],)))
    elif token.startswith("crate::"):
        segments = tuple(seg for seg in token[len("crate::") :].split("::") if seg and seg not in {"self", "*"})
        search_roots.extend(RustSearchRoot(crate_dir, segments) for crate_dir in ctx.rust_crates)
    elif token.startswith("self::"):
        segments = tuple(seg for seg in token[len("self::") :].split("::") if seg and seg not in {"self", "*"})
        search_roots.append(RustSearchRoot(mod_base, segments))
    elif token.startswith("super::"):
        rest = token
        parent_dir = mod_base
        while rest.startswith("super::"):
            parent_dir = parent_dir.parent
            rest = rest[len("super::") :]
        segments = tuple(seg for seg in rest.split("::") if seg and seg not in {"self", "*"})
        search_roots.append(RustSearchRoot(parent_dir, segments))
    candidates = [
        cand
        for root_entry in search_roots
        for length in range(len(root_entry.segments), 0, -1)
        for sub_base in (root_entry.base_dir.joinpath(*root_entry.segments[:length]),)
        for cand in (sub_base.parent / f"{sub_base.name}.rs", sub_base / "mod.rs")
    ]
    for candidate in candidates:
        matched = ctx.canonical_map.get(candidate.resolve())
        if matched is not None:
            return (matched,)
    return ()


# [L3] Resolve Go Local Import
def resolve_go_import(
    token: str,
    file_path: Path,
    ctx: LocalResolverContext,
) -> tuple[Path, ...]:
    """Resolve Go `go.mod` module imports to scanned non-test `.go` files."""
    mod_info = ctx.go_modules.get(file_path.resolve().parent)
    if mod_info is None:
        return ()
    mod_path, mod_root = mod_info
    if token == mod_path:
        target_dir = mod_root
    elif token.startswith(f"{mod_path}/"):
        target_dir = (mod_root / token[len(mod_path) + 1 :]).resolve()
    else:
        return ()
    return ctx.go_dir_files.get(target_dir, ())


# [L3] Resolve Swift Local Import
def resolve_swift_import(
    token: str,
    file_path: Path,
    ctx: LocalResolverContext,
) -> tuple[Path, ...]:
    """Resolve conservative Swift local target directory imports."""
    resolved_dir = file_path.resolve().parent
    return tuple(target for target in ctx.swift_dirs.get(token, ()) if target.resolve().parent != resolved_dir)


# [L3] Advance One Iterative Tarjan Frame
def advance_tarjan_frame(
    deps: dict[Path, tuple[Path, ...]],
    state: TarjanState,
) -> None:
    """Process one neighbor edge or finish a node in iterative Tarjan SCC search."""
    frame = state.call_stack[-1]
    current = frame.node
    neighbors = deps.get(current, ())
    if frame.neighbor_idx >= len(neighbors):
        state.call_stack.pop()
        if state.call_stack:
            parent_node = state.call_stack[-1].node
            state.lowlink[parent_node] = min(state.lowlink[parent_node], state.lowlink[current])
        if state.lowlink[current] != state.indices[current]:
            return
        cut_idx = len(state.tarjan_stack) - 1 - state.tarjan_stack[::-1].index(current)
        scc_members = state.tarjan_stack[cut_idx:]
        del state.tarjan_stack[cut_idx:]
        state.on_stack.difference_update(scc_members)
        state.raw_sccs.append(tuple(sorted(scc_members, key=lambda path_obj: path_obj.as_posix())))
        return
    neighbor = neighbors[frame.neighbor_idx]
    frame.neighbor_idx += 1
    if neighbor not in state.indices:
        state.indices[neighbor] = state.next_index
        state.lowlink[neighbor] = state.next_index
        state.next_index += 1
        state.tarjan_stack.append(neighbor)
        state.on_stack.add(neighbor)
        state.call_stack.append(TarjanFrame(neighbor))
    elif neighbor in state.on_stack:
        state.lowlink[current] = min(state.lowlink[current], state.indices[neighbor])


# [L3] Assign Leaf-First Topological Phases To SCCs
def assign_scc_phases(
    sccs: list[tuple[Path, ...]],
    deps: dict[Path, tuple[Path, ...]],
) -> dict[Path, int]:
    """Compute bottom-up refactor phases where leaf SCCs have phase 0."""
    node_to_scc = {member: scc_idx for scc_idx, group in enumerate(sccs) for member in group}
    scc_deps: dict[int, set[int]] = {scc_idx: set() for scc_idx in range(len(sccs))}
    rev_deps: dict[int, list[int]] = {scc_idx: [] for scc_idx in range(len(sccs))}
    cross_edges = {
        (scc_idx, node_to_scc[dep])
        for scc_idx, group in enumerate(sccs)
        for member in group
        for dep in deps.get(member, ())
        if node_to_scc[dep] != scc_idx
    }
    for src_scc, dep_scc in cross_edges:
        scc_deps[src_scc].add(dep_scc)
        rev_deps[dep_scc].append(src_scc)
    rem_deps = {scc_idx: set(dep_set) for scc_idx, dep_set in scc_deps.items()}
    scc_phase: dict[int, int] = {}
    ready = [scc_idx for scc_idx, dep_set in rem_deps.items() if not dep_set]
    for scc_idx in ready:
        scc_phase[scc_idx] = 0
    while ready:
        cur_scc = ready.pop()
        for parent_scc in rev_deps[cur_scc]:
            rem_deps[parent_scc].discard(cur_scc)
        newly_ready = [parent_scc for parent_scc in rev_deps[cur_scc] if not rem_deps[parent_scc] and parent_scc not in scc_phase]
        for parent_scc in newly_ready:
            scc_phase[parent_scc] = 1 + max(scc_phase[dep_scc] for dep_scc in scc_deps[parent_scc])
        ready.extend(newly_ready)
    return {member: scc_phase[scc_idx] for scc_idx, group in enumerate(sccs) for member in group}
