"""What each CANON-02 boundary category covers under one config (pure; one row per category)."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.rules.canon02_boundaries import io_active, shell_active, unmapped_active


class CoverageRow(NamedTuple):
    category: str
    active: bool
    entries: tuple[str, ...]


# [L0] One Row Per Boundary Category, In Fixed Order, With The Entries It Reads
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
