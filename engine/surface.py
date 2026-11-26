"""Matching-surface verification classifier for Topdown `--receipt` reports."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from engine.ast_collect import collect_block_functions, collect_member_containers, collect_top_functions
from engine.boundaries import BoundaryConfig, extract_imports, is_inside_dirs, matches_io_import
from engine.models import FnKey
from engine.specs import LanguageSpec, is_svelte_path, spec_for_language, spec_for_path
from engine.suppress import collect_tree_comment_lines
from engine.tier_graph import collect_module_tier_context, compute_all_pairs_longest_paths, compute_tier_bounds

UI_SURFACE_EXTENSIONS = frozenset({".svelte", ".tsx", ".jsx"})


@dataclass(frozen=True)
class FileSurface:
    """Observed execution-surface signals for a single analyzed source file."""

    path: Path
    has_l0_tag_or_entry: bool
    has_io_import: bool
    is_ui_file: bool
    in_shell_dir: bool


# [L1] Collect File Verification Surface
def collect_file_surface(
    source: str,
    file_path: Path,
    config: BoundaryConfig | None,
) -> FileSurface:
    """Inspect a source file for L0 entrypoints, I/O imports, UI suffix, and shell_dirs membership."""
    is_ui_file = file_path.suffix.lower() in UI_SURFACE_EXTENSIONS
    in_shell_dir = (
        config is not None
        and bool(config.shell_dirs)
        and is_inside_dirs(file_path, config.root_dir, config.shell_dirs)
    )
    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        has_l0, has_io = (
            inspect_spec_surface(source, str(file_path), spec=spec, config=config)
            if spec is not None
            else (False, False)
        )
        return FileSurface(file_path, has_l0, has_io, is_ui_file, in_shell_dir)

    from engine.svelte import extract_svelte_scripts

    has_l0 = False
    has_io = False
    for block in extract_svelte_scripts(source, str(file_path)):
        block_spec = spec_for_language(block.lang)
        if block_spec is None:
            continue
        block_l0, block_io = inspect_spec_surface(
            block.padded_source, str(file_path), spec=block_spec, config=config
        )
        has_l0 = has_l0 or block_l0
        has_io = has_io or block_io
    return FileSurface(file_path, has_l0, has_io, is_ui_file, in_shell_dir)


# [L2] Classify Touched Verification Surface
def classify_verification_surface(surfaces: tuple[FileSurface, ...]) -> tuple[str, str]:
    """Classify the matching verification proof expectation for touched source files."""
    if not surfaces:
        return ("Advisory", "0 source files matched; no executable surface changes analyzed")
    l0_or_io_count = sum(1 for surface in surfaces if surface.has_l0_tag_or_entry or surface.has_io_import)
    ui_count = sum(1 for surface in surfaces if surface.is_ui_file)
    shell_count = sum(1 for surface in surfaces if surface.in_shell_dir)
    categories = (
        (l0_or_io_count, "L0/I/O"),
        (ui_count, "UI"),
        (shell_count, "shell_dir"),
    )
    parts = [f"{count} {label}" for count, label in categories if count > 0]
    if not parts:
        return (
            "Advisory",
            "Pure L1-L3 unit/property tests match touched surface (0 L0/I/O/UI/shell files touched)",
        )
    breakdown = ", ".join(parts)
    return (
        "Advisory",
        f"Executable L0/UI/boundary run required (touched: {breakdown}); compile-only or mocked I/O is INCONCLUSIVE",
    )


# [L2] Inspect Parsed Spec Surface
def inspect_spec_surface(
    source: str,
    file_path: str,
    *,
    spec: LanguageSpec,
    config: BoundaryConfig | None,
) -> tuple[bool, bool]:
    """Return (has_l0_tag_or_entry, has_io_import) for a single parsed language unit."""
    from tree_sitter_language_pack import get_parser

    parser = get_parser(spec.name)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    io_prefixes = (
        spec.default_io_imports if config is None or config.use_default_io_imports else ()
    ) + (config.extra_io_imports if config is not None else ())
    has_io_import = any(
        matches_io_import(target, io_prefixes)
        for _, target in extract_imports(tree.root_node, source_bytes, spec)
    )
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
    call_graph, declared_tags, _, _ = collect_module_tier_context(
        top_functions,
        source_bytes,
        file_path,
        spec=spec,
        comment_sets=(line_comment_lines, comment_lines),
        extra_end_lines=extra_ends,
    )
    fn_keys: list[FnKey] = [(entry.name, entry.start_line) for entry in top_functions]
    dist_map = compute_all_pairs_longest_paths(fn_keys, call_graph)
    bounds_map = compute_tier_bounds(fn_keys, dist_map, declared_tags=declared_tags)
    has_l0_tag_or_entry = any(
        declared_tags.get(fn_key) == 0
        or (declared_tags.get(fn_key) is None and bounds_map[fn_key].valid_tiers == ["L0"])
        for fn_key in fn_keys
    )
    return has_l0_tag_or_entry, has_io_import
