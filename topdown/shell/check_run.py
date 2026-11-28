"""`topdown check` orchestration: scan once, dispatch to a mode, and map results to exit codes."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import typer

from topdown.core.models import Violation
from topdown.core.report.baseline import BaselineCounts, filter_with_baseline
from topdown.core.report.receipt import ReceiptStats, count_waivers, format_verification_receipt
from topdown.core.report.surface import collect_file_surface
from topdown.core.rule_levels import has_blocking, promote_strict
from topdown.core.rules.canon05_flow import collect_cc_hotspots
from topdown.shell import check_output, plan_run, runner
from topdown.shell.check_options import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_VIOLATIONS,
    CheckOptions,
    load_baseline,
    validate_options,
    write_baseline_file,
)


class Findings(NamedTuple):
    """Violations after the optional baseline filter and baseline-suppressed count."""

    violations: tuple[Violation, ...]
    suppressed: int | None


# [L0] Scan Once, Run The Selected Mode, And Return The Process Exit Code
def run_check(options: CheckOptions) -> int:
    usage_error = validate_options(options)
    if usage_error is not None:
        return _fail(usage_error)
    changed = None if options.refactor_plan else options.changed_ref
    session, error = runner.scan_paths(
        options.paths, config_path=options.config_path, changed_ref=changed
    )
    if session is None:
        return _fail(error or "Scan failed.")
    baseline, baseline_error = _load_optional_baseline(options)
    if baseline_error is not None:
        return _fail(baseline_error)
    for message in (*session.warnings, *session.parse_errors):
        typer.echo(message, err=True)
    code = (
        plan_run.run_plan(options, session, baseline)
        if options.refactor_plan
        else _run_mode(options, session, baseline)
    )
    # Violations win (exit 1); otherwise a file that could not be fully parsed exits 2, never 0
    if code == EXIT_VIOLATIONS:
        return code
    return EXIT_ERROR if session.parse_errors else code


# [L1] Outline, X-Ray, Or The Violation Report (Default / Receipt / Baseline Writer)
def _run_mode(
    options: CheckOptions, session: runner.ScanSession, baseline: BaselineCounts | None
) -> int:
    coverage = check_output.coverage_of(session.targets, session.parsed)
    if options.outline:
        labels = tuple(parsed.rel_posix_path for parsed in session.parsed)
        check_output.emit_outline(
            session.parsed,
            labels,
            coverage,
            as_json=options.as_json,
            changed_filter=options.changed_ref,
        )
        return EXIT_OK
    if options.xray:
        check_output.emit_xray(
            session.parsed,
            coverage,
            extra_io_imports=session.config.boundaries.extra_io_imports,
            as_json=options.as_json,
            changed_filter=options.changed_ref,
        )
        return EXIT_OK
    violations = runner.evaluate_session(session)
    if options.strict:
        violations = promote_strict(violations)
    if options.write_baseline is not None:
        return _write_baseline(options, violations)
    return _report(options, session, _apply_baseline(violations, baseline))


# [L2] Print The Receipt Or The Violation Report; Exit 1 Only When A block Finding Remains
def _report(options: CheckOptions, session: runner.ScanSession, findings: Findings) -> int:
    violations = findings.violations
    if options.receipt:
        stats = _receipt_stats(options, session, findings.suppressed)
        typer.echo(format_verification_receipt(stats, violations))
    else:
        check_output.emit_violations(
            sorted(violations, key=lambda entry: (entry.path, entry.line)),
            check_output.coverage_of(session.targets, session.parsed),
            as_json=options.as_json,
            changed_filter=options.changed_ref,
            baseline_suppressed=findings.suppressed,
            parse_errors=session.parse_errors,
        )
    return EXIT_VIOLATIONS if has_blocking(violations) else EXIT_OK


# [L3] Receipt Inputs From The Already-Parsed Files (Surfaces, Waivers, CC Hotspots)
def _receipt_stats(
    options: CheckOptions, session: runner.ScanSession, suppressed: int | None
) -> ReceiptStats:
    config = session.config
    show_hotspots = config.thresholds.complexity_mode != "off"
    hotspots = tuple(
        spot
        for parsed in session.parsed
        for spot in (collect_cc_hotspots(parsed, config) if show_hotspots else ())
    )
    boundaries = config.boundaries
    return ReceiptStats(
        files_checked=len(session.targets.files),
        waivers=count_waivers(session.parsed),
        boundaries_enabled=bool(boundaries.pure_dirs) or boundaries.exhaustive_dirs,
        pure_dirs_count=len(boundaries.pure_dirs),
        coverage=check_output.coverage_of(session.targets, session.parsed),
        changed_filter=options.changed_ref,
        surfaces=tuple(collect_file_surface(parsed, config) for parsed in session.parsed),
        cc_hotspots=hotspots,
        baseline_suppressed=suppressed,
        parse_errors=session.parse_errors,
    )


# [L2] Write The Baseline File (Always Exit 0 Unless The Write Fails)
def _write_baseline(options: CheckOptions, violations: Sequence[Violation]) -> int:
    target = options.write_baseline
    if target is None:
        return EXIT_ERROR
    count, error = write_baseline_file(target, tuple(violations))
    if error is not None:
        return _fail(error)
    typer.echo(f"Wrote {count} baseline entries to {target}", err=True)
    return EXIT_OK


# [L3] Filter Violations Through The Baseline When One Was Given
def _apply_baseline(violations: Sequence[Violation], baseline: BaselineCounts | None) -> Findings:
    if baseline is None:
        return Findings(tuple(violations), None)
    outcome = filter_with_baseline(violations, baseline)
    return Findings(tuple(outcome.remaining), outcome.suppressed_count)


# [L3] Baseline Counts When --baseline Was Given
def _load_optional_baseline(options: CheckOptions) -> tuple[BaselineCounts | None, str | None]:
    if options.baseline_path is None:
        return None, None
    counts, error = load_baseline(options.baseline_path)
    if error is not None or counts is None:
        return None, error or f"Invalid baseline file: {options.baseline_path}"
    return counts, None


# [L3] Print A Message To Stderr And Return The Error Exit Code
def _fail(message: str) -> int:
    typer.echo(message, err=True)
    return EXIT_ERROR
