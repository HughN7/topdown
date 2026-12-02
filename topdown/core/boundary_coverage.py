"""What each CANON-02 boundary category covers under one config (pure; one row per category)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import NamedTuple

from topdown.core.config import TopdownConfig, is_rule_enabled
from topdown.core.rules.canon02_boundaries import io_active, shell_active, unmapped_active

# Boundary category -> the CANON-02 rule category its [rules] level switches (forbid: layer-import)
COVERAGE_RULE = {
    "io-import": "io-import",
    "shell-import": "shell-import",
    "unmapped-dir": "unmapped-dir",
    "layer-import": "layer-import",
    "forbid": "layer-import",
}
ACTIVE_LABEL = {
    "io-import": "pure_dirs",
    "shell-import": "shell_dirs",
    "unmapped-dir": "mapped",
    "layer-import": "layers",
}
INACTIVE_NEEDS = {
    "io-import": "needs pure_dirs",
    "shell-import": "needs pure_dirs and shell_dirs",
    "unmapped-dir": "needs exhaustive_dirs = true and a mapped directory",
    "layer-import": "needs layers",
    "forbid": "needs [[boundaries.forbid]]",
}
DISK_LABEL = "disk"
APPROVED_LABEL = "approved (hooks use this too)"


class CoverageRow(NamedTuple):
    category: str
    active: bool
    entries: tuple[str, ...]


# [L0] Coverage Of The On-Disk And Approved Configs The Hooks Judge Under: One Block When Equal,
# Else Two Blocks Labelled `disk:` and `approved (hooks use this too):` (Lines Unindented)
def coverage_sections(disk: TopdownConfig, approved: TopdownConfig) -> list[str]:
    on_disk, on_approved = coverage_lines(disk), coverage_lines(approved)
    if on_disk == on_approved:
        return on_disk
    return [
        f"{DISK_LABEL}:",
        *(f"  {line}" for line in on_disk),
        f"{APPROVED_LABEL}:",
        *(f"  {line}" for line in on_approved),
    ]


# [L1] Coverage Lines Of One Config (Rows, Then The [rules] Levels That Switch Them Off)
def coverage_lines(config: TopdownConfig) -> list[str]:
    return coverage_text(boundary_coverage(config), off=off_categories(config))


# [L2] One Row Per Boundary Category, In Fixed Order, With The Entries It Reads
def boundary_coverage(config: TopdownConfig) -> tuple[CoverageRow, ...]:
    cfg = config.boundaries
    mapped = (*cfg.pure_dirs, *cfg.shell_dirs, *config.exclude_dirs)
    edges: list[str] = []
    for edge in cfg.forbid:
        edges.extend((edge.source, edge.target))
    return (
        CoverageRow("io-import", io_active(config), cfg.pure_dirs),
        CoverageRow("shell-import", shell_active(config), cfg.shell_dirs),
        CoverageRow("unmapped-dir", unmapped_active(config), mapped),
        CoverageRow("layer-import", bool(cfg.layers), cfg.layers),
        CoverageRow("forbid", bool(cfg.forbid), tuple(edges)),
    )


# [L3] Boundary Categories Whose CANON-02 [rules] Level Is Off
def off_categories(config: TopdownConfig) -> frozenset[str]:
    return frozenset(
        category
        for category, rule in COVERAGE_RULE.items()
        if not is_rule_enabled("CANON-02", rule, config)
    )


# [L3] One Line Per Boundary Category: Active (What It Reads), Inactive (What It Needs), Or Off
def coverage_text(rows: Sequence[CoverageRow], off: Collection[str] = ()) -> list[str]:
    lines: list[str] = []
    for row in rows:
        if row.category in off:
            rule = COVERAGE_RULE[row.category]
            lines.append(f"{row.category}: off by [rules] (CANON-02/{rule} = off)")
        elif not row.active:
            lines.append(f"{row.category}: inactive ({INACTIVE_NEEDS[row.category]})")
        elif row.category == "forbid":  # Why: entries are flat (from, to, from, to, ...)
            pairs = zip(row.entries[0::2], row.entries[1::2], strict=True)
            reads = ", ".join(f"{source} -> {target}" for source, target in pairs)
            lines.append(f"forbid: active ({reads})")
        else:
            label = ACTIVE_LABEL[row.category]
            lines.append(f"{row.category}: active ({label}: {', '.join(row.entries)})")
    return lines
