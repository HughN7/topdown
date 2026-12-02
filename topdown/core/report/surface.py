"""Matching-surface verification classifier (L0/I-O/UI/shell) over ParsedFile."""

from __future__ import annotations

from dataclasses import dataclass

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, ParsedFile
from topdown.core.report.tier_bounds import block_tier_bounds
from topdown.core.rules.layer_entry import entry_covers
from topdown.core.specs import matches_io_import

UI_SURFACE_EXTENSIONS = (".svelte", ".tsx", ".jsx")
SURFACE_EMPTY = "0 source files matched; no executable surface changes analyzed"
SURFACE_PURE = (
    "Pure L1-L3 unit/property tests match touched surface (0 L0/I/O/UI/shell files touched)"
)
SURFACE_REQUIRED = (
    "Executable L0/UI/boundary run required (touched: {parts}); "
    "compile-only or mocked I/O is INCONCLUSIVE"
)


@dataclass(frozen=True)
class FileSurface:
    """Observed execution-surface signals for a single analyzed source file."""

    path: str
    has_l0_tag_or_entry: bool
    has_io_import: bool
    is_ui_file: bool
    in_shell_dir: bool


# [L0] Collect File Verification Surface
def collect_file_surface(parsed: ParsedFile, config: TopdownConfig) -> FileSurface:
    rel = parsed.rel_posix_path
    shell_dirs = config.boundaries.shell_dirs
    in_shell = any(entry_covers(prefix, rel) for prefix in shell_dirs)
    has_l0 = any(_block_has_l0(block) for block in parsed.blocks)
    has_io = any(_block_has_io(block, config) for block in parsed.blocks)
    return FileSurface(rel, has_l0, has_io, rel.lower().endswith(UI_SURFACE_EXTENSIONS), in_shell)


# [L1] Classify Touched Verification Surface
def classify_verification_surface(surfaces: tuple[FileSurface, ...]) -> tuple[str, str]:
    if not surfaces:
        return ("Advisory", SURFACE_EMPTY)
    categories = (
        (
            sum(1 for surface in surfaces if surface.has_l0_tag_or_entry or surface.has_io_import),
            "L0/I/O",
        ),
        (sum(1 for surface in surfaces if surface.is_ui_file), "UI"),
        (sum(1 for surface in surfaces if surface.in_shell_dir), "shell_dir"),
    )
    parts = [f"{count} {label}" for count, label in categories if count > 0]
    if not parts:
        return ("Advisory", SURFACE_PURE)
    return ("Advisory", SURFACE_REQUIRED.format(parts=", ".join(parts)))


# [L3] Does The Block Declare Or Infer An L0 Entry
def _block_has_l0(block: ParsedBlock) -> bool:
    bounds = block_tier_bounds(block)
    return any(
        block.declared_tags.get(key) == 0
        or (block.declared_tags.get(key) is None and tuple(bounds[key].valid_tiers) == ("L0",))
        for key in bounds
    )


# [L3] Does The Block Import A Default Or Extra I/O Module
def _block_has_io(block: ParsedBlock, config: TopdownConfig) -> bool:
    boundaries = config.boundaries
    defaults = block.spec.default_io_imports if boundaries.use_default_io_imports else ()
    prefixes = defaults + boundaries.extra_io_imports
    return any(matches_io_import(target, prefixes) for _, target in block.imports)
