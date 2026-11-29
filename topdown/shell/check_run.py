"""`topdown check` orchestration: scan once, dispatch to a mode, and map results to exit codes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import typer

from topdown.core.models import ParsedFile, Violation
from topdown.core.report.balance import balance_of, merge_tallies, tally_balance
from topdown.core.report.baseline import BaselineCounts
from topdown.core.report.coverage import CoverageStats
from topdown.core.report.receipt import ReceiptStats, format_verification_receipt
from topdown.core.rule_levels import has_blocking, promote_strict
from topdown.shell import check_output, plan_run, runner
from topdown.shell.changed_diff import ChangedOutcome, evaluate_changed
from topdown.shell.check_baseline import baseline_base, rebase_paths, unsuppressed_positions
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
    """Violations with their governing roots (labels when several ran), and the baseline count."""

    violations: tuple[Violation, ...]
    roots: tuple[str, ...] | None
    suppressed: int | None
    origins: tuple[Path, ...] = ()
    preexisting: int | None = None
    notices: tuple[str, ...] = ()
    syntax_blocked: bool = False


# [L0] Scan Once Per Governing Config, Run The Selected Mode, And Return The Process Exit Code
def run_check(options: CheckOptions) -> int:
    usage_error = validate_options(options)
    if usage_error is not None:
        return _fail(usage_error)
    changed = None if options.refactor_plan else options.changed_ref
    sessions, error = runner.scan_grouped(
        options.paths,
        config_path=options.config_path,
        changed_ref=changed,
        single_root=_is_single_root_mode(options),
    )
    if not sessions:
        return _fail(error or "Scan failed.")
    baseline, baseline_error = _load_optional_baseline(options)
    if baseline_error is not None:
        return _fail(baseline_error)
    for session in sessions:
        for message in (*session.warnings, *session.parse_errors):
            typer.echo(message, err=True)
    code = (
        plan_run.run_plan(options, sessions[0], baseline)
        if options.refactor_plan
        else _run_mode(options, sessions, baseline)
    )
    # Violations win (exit 1); otherwise a file that could not be fully parsed exits 2, never 0
    if code == EXIT_VIOLATIONS:
        return code
    return EXIT_ERROR if _all_parse_errors(sessions) else code


# [L3] Modes That Keep The First Root For Every Target (One Config Governs The Whole Scan)
def _is_single_root_mode(options: CheckOptions) -> bool:
    return options.outline or options.xray or options.refactor_plan


# [L1] Outline, X-Ray, Or The Violation Report (Default / Receipt / Baseline Writer)
def _run_mode(
    options: CheckOptions, sessions: Sequence[runner.ScanSession], baseline: BaselineCounts | None
) -> int:
    if options.outline or options.xray:
        return _run_view(options, sessions[0])
    findings = _collect_findings(options, sessions)
    if options.write_baseline is not None:
        return _write_baseline(options, findings, sessions)
    return _report(options, sessions, _apply_baseline(options, findings, baseline, sessions))


# [L2] Print --outline Or --xray For The First Root (Always Exit 0)
def _run_view(options: CheckOptions, session: runner.ScanSession) -> int:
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
    check_output.emit_xray(
        session.parsed,
        coverage,
        extra_io_imports=session.config.boundaries.extra_io_imports,
        as_json=options.as_json,
        changed_filter=options.changed_ref,
    )
    return EXIT_OK


# [L2] Every Group's Violations (Strict-Promoted), Each Tagged With Its Root When Several Ran
def _collect_findings(options: CheckOptions, sessions: Sequence[runner.ScanSession]) -> Findings:
    violations: list[Violation] = []
    roots: list[str] = []
    origins: list[Path] = []
    outcomes: list[ChangedOutcome] = []
    for session in sessions:
        outcome = _session_outcome(options, session)
        outcomes.append(outcome)
        violations.extend(outcome.violations)
        roots.extend([_root_label(session.config_root)] * len(outcome.violations))
        origins.extend([session.config_root] * len(outcome.violations))
    multi_root = len(sessions) > 1
    diffed = options.changed_ref is not None
    return Findings(
        tuple(violations),
        tuple(roots) if multi_root else None,
        None,
        tuple(origins),
        sum(outcome.preexisting for outcome in outcomes) if diffed else None,
        tuple(note for outcome in outcomes for note in outcome.notices),
        any(outcome.syntax_blocked for outcome in outcomes),
    )


# [L3] One Group's Violations (New Since The Ref Under --changed), Strict-Promoted When Asked
def _session_outcome(options: CheckOptions, session: runner.ScanSession) -> ChangedOutcome:
    if options.changed_ref is None:
        outcome = ChangedOutcome(runner.evaluate_session(session), 0, (), False)
    else:
        outcome = evaluate_changed(session, options.changed_ref)
    if not options.strict:
        return outcome
    return outcome._replace(violations=promote_strict(outcome.violations))


# [L2] Print The Receipt Or The Violation Report; Exit 1 Only When A block Finding Remains
def _report(
    options: CheckOptions, sessions: Sequence[runner.ScanSession], findings: Findings
) -> int:
    for notice in findings.notices:
        typer.echo(notice, err=True)
    if options.receipt:
        stats = _receipt_stats(options, sessions, findings)
        typer.echo(format_verification_receipt(stats, findings.violations))
    else:
        check_output.emit_violations(
            findings.violations,
            _run_coverage(sessions),
            as_json=options.as_json,
            changed_filter=options.changed_ref,
            baseline_suppressed=findings.suppressed,
            parsed=_all_parsed(sessions),
            roots=findings.roots,
            preexisting=findings.preexisting,
        )
    blocked = has_blocking(findings.violations) or findings.syntax_blocked
    return EXIT_VIOLATIONS if blocked else EXIT_OK


# [L3] Receipt Stats Plus The Balance Metric, Pooled Over Every Group (Each Group Keeps Its Bands)
def _receipt_stats(
    options: CheckOptions, sessions: Sequence[runner.ScanSession], findings: Findings
) -> ReceiptStats:
    stats = check_output.receipt_stats(
        sessions, changed_ref=options.changed_ref, suppressed=findings.suppressed
    )
    tally = merge_tallies(tally_balance(session.parsed, session.config) for session in sessions)
    return replace(stats, balance=balance_of(tally))


# [L3] Coverage Summed Over Every Group's Targets
def _run_coverage(sessions: Sequence[runner.ScanSession]) -> CoverageStats:
    return check_output.merge_coverage(
        [check_output.coverage_of(session.targets, session.parsed) for session in sessions]
    )


# [L3] Every Group's ParsedFile Batch In Scan Order
def _all_parsed(sessions: Sequence[runner.ScanSession]) -> tuple[ParsedFile, ...]:
    return tuple(unit for session in sessions for unit in session.parsed)


# [L3] Every Group's Parse Errors In Scan Order
def _all_parse_errors(sessions: Sequence[runner.ScanSession]) -> tuple[str, ...]:
    return tuple(error for session in sessions for error in session.parse_errors)


# [L3] A Governing Root As Printed: Posix Path Relative To The CWD ("." For The CWD Itself)
def _root_label(config_root: Path) -> str:
    return runner.relative_posix(config_root, Path.cwd().resolve())


# [L2] Write The Baseline File, Paths Relative To The Invocation Base (Exit 0 Unless Write Fails)
def _write_baseline(
    options: CheckOptions, findings: Findings, sessions: Sequence[runner.ScanSession]
) -> int:
    target = options.write_baseline
    if target is None:
        return EXIT_ERROR
    base = baseline_base(target, [session.config_root for session in sessions])
    rebased = rebase_paths(findings.violations, findings.origins, base)
    count, error = write_baseline_file(target, tuple(rebased), accept_new=options.accept_new)
    if error is not None:
        return _fail(error)
    typer.echo(f"Wrote {count} baseline entries to {target}", err=True)
    return EXIT_OK


# [L3] Filter Violations Through The Baseline When One Was Given (Matched On Base-Relative Paths)
def _apply_baseline(
    options: CheckOptions,
    findings: Findings,
    baseline: BaselineCounts | None,
    sessions: Sequence[runner.ScanSession],
) -> Findings:
    if baseline is None or options.baseline_path is None:
        return findings
    base = baseline_base(options.baseline_path, [session.config_root for session in sessions])
    rebased = rebase_paths(findings.violations, findings.origins, base)
    positions, suppressed = unsuppressed_positions(rebased, baseline)
    roots = findings.roots
    return findings._replace(
        violations=tuple(findings.violations[position] for position in positions),
        roots=tuple(roots[position] for position in positions) if roots is not None else None,
        suppressed=suppressed,
        origins=tuple(findings.origins[position] for position in positions),
    )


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
