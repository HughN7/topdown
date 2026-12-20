"""Refactor-plan payload builder: single-parse DAG, Tarjan phases, and annotated queue (pure)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.graph.local_imports import build_local_import_graph
from topdown.core.graph.tarjan import TarjanResult, compute_tarjan_sccs
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.coverage import CoverageStats
from topdown.core.report.schema import SCHEMA_VERSION
from topdown.core.report.surface import collect_file_surface
from topdown.core.report.xray import xray_payload, xray_summary

Row = dict[str, object]


class HotspotRow(NamedTuple):
    """Pre-measured CC hotspot (CC above the threshold) for one function."""

    name: str
    line: int
    cc: int
    sloc: int
    mass: float


class QueueSortKey(NamedTuple):
    """Ordering key: phase, cycle membership, violations, churn, complexity mass, path."""

    phase: int
    cycle: int
    violations: int
    churn: int
    mass: float
    path: str


@dataclass(frozen=True)
class FileFacts:
    """Pre-evaluated per-file inputs (violations after baseline filtering, CC data)."""

    violations: tuple[Violation, ...] = ()
    hotspots: tuple[HotspotRow, ...] = ()
    complexity_mass: float = 0.0
    suppressed: int = 0


@dataclass(frozen=True)
class Workspace:
    """Caller-supplied manifests: go.mod dir -> module path, Rust crate dirs, Py roots."""

    go_modules: dict[str, str]
    rust_crates: tuple[str, ...] = ()
    python_roots: tuple[str, ...] = ("",)


@dataclass(frozen=True)
class PlanScope:
    """Coverage and view filters; `visible_files=None` means every file is in the queue."""

    coverage: CoverageStats
    visible_files: frozenset[str] | None = None
    changed_filter: str | None = None
    baseline_active: bool = False


@dataclass(frozen=True)
class PlanRequest:
    """Everything the planner needs; the full DAG is always built over `parsed_files`."""

    parsed_files: tuple[ParsedFile, ...]
    facts: dict[str, FileFacts]
    config: TopdownConfig
    workspace: Workspace
    scope: PlanScope
    dead_code_commands: tuple[str, ...] = ()


# Build The Refactor Plan Payload (legacy `--refactor-plan --json` shape)
def build_refactor_plan_data(
    request: PlanRequest, churn_counts: dict[str, int] | None = None
) -> dict[str, object]:
    ws = request.workspace
    deps = build_local_import_graph(
        request.parsed_files,
        go_modules=ws.go_modules,
        rust_crates=ws.rust_crates,
        python_roots=ws.python_roots,
    )
    tarjan = compute_tarjan_sccs(
        tuple(parsed.rel_posix_path for parsed in request.parsed_files), deps
    )
    dependents: dict[str, list[str]] = {
        parsed.rel_posix_path: [] for parsed in request.parsed_files
    }
    for src, targets in deps.items():
        for dep in targets:
            dependents[dep].append(src)
    visible = request.scope.visible_files
    queue = [
        _node_row(
            parsed,
            request,
            tarjan,
            deps=deps[parsed.rel_posix_path],
            dependents=dependents[parsed.rel_posix_path],
            churn_counts=churn_counts,
        )
        for parsed in request.parsed_files
        if visible is None or parsed.rel_posix_path in visible
    ]
    queue.sort(key=lambda row: _sort_key(row, churn_counts is not None))
    cycles = _cycles_payload(tarjan, visible)
    suppressed = sum(request.facts.get(str(row["path"]), FileFacts()).suppressed for row in queue)
    return {
        "schema_version": SCHEMA_VERSION,
        "backend": "tree-sitter",
        "coverage": asdict(request.scope.coverage),
        **({"baseline_suppressed": suppressed} if request.scope.baseline_active else {}),
        **(
            {"changed_filter": request.scope.changed_filter}
            if request.scope.changed_filter is not None
            else {}
        ),
        "summary": _summary(queue, len(cycles)),
        "cycles": cycles,
        "suggested_dead_code_commands": list(request.dead_code_commands),
        "queue": queue,
    }


# Annotated Queue Node For One File
def _node_row(
    parsed: ParsedFile,
    request: PlanRequest,
    tarjan: TarjanResult,
    *,
    deps: tuple[str, ...],
    dependents: list[str],
    churn_counts: dict[str, int] | None,
) -> Row:
    path = parsed.rel_posix_path
    facts = request.facts.get(path, FileFacts())
    by_rule: dict[str, int] = {}
    for entry in facts.violations:
        by_rule[entry.rule] = by_rule.get(entry.rule, 0) + 1
    xray = xray_payload(parsed, extra_io_imports=request.config.boundaries.extra_io_imports)
    surface = collect_file_surface(parsed, request.config)
    needs_exec = (
        surface.has_l0_tag_or_entry
        or surface.has_io_import
        or surface.is_ui_file
        or surface.in_shell_dir
    )
    cycle_id = tarjan.cycle_ids[path]
    row: Row = {
        "path": path,
        "phase": tarjan.phases[path],
        "in_cycle": cycle_id is not None,
        "cycle_id": cycle_id,
        "local_deps": sorted(deps),
        "local_dependents": sorted(dependents),
        "violations_count": len(facts.violations),
        "violations_by_rule": {key: by_rule[key] for key in sorted(by_rule)},
        "xray_summary": xray_summary(xray),
        "cc_hotspots": [
            {
                "name": spot.name,
                "line": spot.line,
                "cc": spot.cc,
                "sloc": spot.sloc,
                "mass": spot.mass,
            }
            for spot in facts.hotspots
        ],
        "complexity_mass": facts.complexity_mass,
        "verification_surface": "executable-required" if needs_exec else "pure",
    }
    if churn_counts is not None:
        row["churn_commits"] = churn_counts.get(path, 0)
    return row


# Deterministic Queue Ordering (churn participates only when supplied)
def _sort_key(row: Row, with_churn: bool) -> QueueSortKey:
    churn = int(str(row.get("churn_commits", 0))) if with_churn else 0
    return QueueSortKey(
        int(str(row["phase"])),
        -int(bool(row["in_cycle"])),
        -int(str(row["violations_count"])),
        -churn,
        -float(str(row["complexity_mass"])),
        str(row["path"]),
    )


# Multi-File Cycle Entries (limited to groups touching the visible set)
def _cycles_payload(tarjan: TarjanResult, visible: frozenset[str] | None) -> list[Row]:
    payload: list[Row] = []
    for group in tarjan.sccs:
        if len(group) > 1 and (visible is None or any(member in visible for member in group)):
            payload.append({"id": str(tarjan.cycle_ids[group[0]]), "files": sorted(group)})
    return payload


# Aggregate Plan Summary
def _summary(queue: list[Row], cycle_count: int) -> Row:
    return {
        "files": len(queue),
        "phases": len({int(str(row["phase"])) for row in queue}),
        "cycles": cycle_count,
        "total_violations": sum(int(str(row["violations_count"])) for row in queue),
        "cc_hotspots": sum(
            len(row["cc_hotspots"]) for row in queue if isinstance(row["cc_hotspots"], list)
        ),
    }
