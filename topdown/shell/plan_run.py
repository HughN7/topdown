"""`--refactor-plan` execution: per-file facts from one parse, DAG plan, text or JSON output."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import typer

from topdown.core.config import TopdownConfig
from topdown.core.config_overrides import config_for_path
from topdown.core.graph.plan_builder import (
    FileFacts,
    HotspotRow,
    PlanRequest,
    PlanScope,
    build_refactor_plan_data,
)
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.baseline import BaselineCounts, filter_with_baseline
from topdown.core.report.coverage import format_coverage_summary
from topdown.core.report.refactor_plan_fmt import format_refactor_plan_text
from topdown.core.rules.canon05_flow import measure_file_functions, select_hotspots
from topdown.shell import runner
from topdown.shell.check_options import EXIT_ERROR, EXIT_OK, CheckOptions
from topdown.shell.check_output import coverage_of
from topdown.shell.discovery import ScanTargets, filter_targets_to_changed
from topdown.shell.git import resolve_changed_paths
from topdown.shell.verify_discovery import discover_dead_code_commands
from topdown.shell.workspace import discover_workspace


# [L0] Build And Print The Refactor Plan Over The Full Scan (`--changed` only narrows the queue)
def run_plan(
    options: CheckOptions, session: runner.ScanSession, baseline: BaselineCounts | None
) -> int:
    visible, targets, error = _visible_files(options, session)
    if error is not None:
        typer.echo(error, err=True)
        return EXIT_ERROR
    coverage = coverage_of(targets, session.parsed)
    request = PlanRequest(
        parsed_files=session.parsed,
        facts=_build_facts(session, baseline),
        config=session.config,
        workspace=discover_workspace(session.parsed, session.config_root),
        scope=PlanScope(coverage, visible, options.changed_ref, baseline is not None),
        dead_code_commands=discover_dead_code_commands(session.config_root),
    )
    churn = runner.collect_git_churn(session.config_root) if options.churn else None
    payload = build_refactor_plan_data(request, churn)
    if options.as_json:
        typer.echo(json.dumps(payload, indent=2))
        return EXIT_OK
    typer.echo(format_refactor_plan_text(payload))
    total, suppressed = _summary_counts(payload)
    summary = format_coverage_summary(
        coverage,
        violation_count=total,
        changed_filter=options.changed_ref,
        baseline_suppressed=suppressed,
    )
    typer.echo(summary, err=True)
    return EXIT_OK


# [L1] Rel-Path Set Visible In The Queue (None = all) Plus The Targets That Define Coverage
def _visible_files(
    options: CheckOptions, session: runner.ScanSession
) -> tuple[frozenset[str] | None, ScanTargets, str | None]:
    if options.changed_ref is None:
        return None, session.targets, None
    changed, error = resolve_changed_paths(Path(options.paths[0]).resolve(), options.changed_ref)
    if error is not None or changed is None:
        return None, session.targets, error or "Failed to resolve git changed paths."
    active = filter_targets_to_changed(session.targets, changed)
    kept = {str(path.resolve()) for path in active.files}
    visible = frozenset(
        entry.rel_posix_path for entry in session.parsed if entry.abs_path_str in kept
    )
    return visible, active, None


# [L1] Per-File Violations (Post-Baseline), CC Hotspots, Mass, And Suppressed Counts
def _build_facts(
    session: runner.ScanSession, baseline: BaselineCounts | None
) -> dict[str, FileFacts]:
    violations = runner.evaluate_session(session)
    remaining, suppressed = _split_baseline(violations, baseline)
    kept: dict[str, list[Violation]] = {}
    for entry in remaining:
        kept.setdefault(entry.path, []).append(entry)
    return {
        parsed.rel_posix_path: replace(
            _file_facts(
                parsed,
                config_for_path(session.config, parsed.rel_posix_path),
                tuple(kept.get(parsed.rel_posix_path, ())),
            ),
            suppressed=suppressed.get(parsed.rel_posix_path, 0),
        )
        for parsed in session.parsed
    }


# [L2] Facts For One File From Its Measured Functions
def _file_facts(
    parsed: ParsedFile, config: TopdownConfig, violations: tuple[Violation, ...]
) -> FileFacts:
    limit = config.thresholds.max_complexity
    measures = measure_file_functions(parsed)
    show = config.thresholds.complexity_mode != "off"
    spots = select_hotspots(measures, limit) if show else []
    return FileFacts(
        violations=violations,
        hotspots=tuple(
            HotspotRow(item.name, item.line, item.cc, item.sloc, item.mass) for item in spots
        ),
        complexity_mass=round(sum(item.mass for item in measures), 2),
    )


# [L2] Baseline-Filtered Violations And Per-Path Suppressed Counts
def _split_baseline(
    violations: Sequence[Violation], baseline: BaselineCounts | None
) -> tuple[list[Violation], dict[str, int]]:
    if baseline is None:
        return list(violations), {}
    outcome = filter_with_baseline(violations, baseline)
    suppressed: dict[str, int] = {}
    for entry in violations:
        suppressed[entry.path] = suppressed.get(entry.path, 0) + 1
    for entry in outcome.remaining:
        suppressed[entry.path] -= 1
    return outcome.remaining, suppressed


# [L3] (total_violations, baseline_suppressed) From A Plan Payload
def _summary_counts(payload: dict[str, object]) -> tuple[int, int | None]:
    summary = payload.get("summary")
    total = summary.get("total_violations") if isinstance(summary, dict) else 0
    suppressed = payload.get("baseline_suppressed")
    return (
        total if isinstance(total, int) else 0,
        suppressed if isinstance(suppressed, int) else None,
    )
