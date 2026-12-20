"""`topdown check` orchestration: scan once, dispatch to a mode, and map results to exit codes."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import typer

from topdown.core.models import ParsedFile, Violation
from topdown.core.report.balance import balance_of, merge_tallies, tally_balance
from topdown.core.report.baseline import BaselineCounts
from topdown.core.report.receipt import ReceiptStats, format_verification_receipt
from topdown.core.report.receipt_json import receipt_json_payload
from topdown.core.rule_levels import has_blocking, promote_strict
from topdown.shell import check_output, plan_run, runner
from topdown.shell.changed_diff import ChangedOutcome, evaluate_changed
from topdown.shell.check_baseline import (
    baseline_base,
    load_config_baseline,
    rebase_paths,
    unsuppressed_positions,
)
from topdown.shell.check_options import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_VIOLATIONS,
    CheckOptions,
    load_baseline,
    validate_options,
    write_baseline_file,
)
from topdown.shell.tier_tag_notice import tier_tag_removed_notice


class Findings(NamedTuple):
    """Violations with their governing roots (labels when several ran), and the baseline count."""

    violations: tuple[Violation, ...]
    roots: tuple[str, ...] | None
    suppressed: int | None
    origins: tuple[Path, ...] = ()
    preexisting: int | None = None
    notices: tuple[str, ...] = ()
    syntax_blocked: bool = False


# [entry] Scan Once Per Governing Config, Run The Selected Mode, And Return The Process Exit Code
def run_check(options: CheckOptions) -> int:
    usage_error = validate_options(options)
    if usage_error is not None:
        return _fail(usage_error)
    changed = None if options.refactor_plan else options.changed_ref
    sessions, error = runner.scan_grouped(
        options.paths,
        config_path=options.config_path,
        changed_ref=changed,
        single_root=options.outline or options.xray or options.refactor_plan,
    )
    if not sessions:
        return _fail(error or "Scan failed.")
    baseline, baseline_error = _load_optional_baseline(options)
    if baseline_error is not None:
        return _fail(baseline_error)
    configured, cfg_baseline_error = _load_configured_baselines(options, sessions)
    if cfg_baseline_error is not None:
        return _fail(cfg_baseline_error)
    for session in sessions:
        for message in (*session.warnings, *session.parse_errors):
            typer.echo(message, err=True)
    _emit_retired_notices(options, sessions)
    plan_baseline = (
        baseline if options.baseline_path is not None else configured.get(sessions[0].config_root)
    )
    code = (
        plan_run.run_plan(options, sessions[0], plan_baseline)
        if options.refactor_plan
        else _run_mode(options, sessions, baseline, configured)
    )
    # Violations win (exit 1); otherwise a file that could not be fully parsed exits 2, never 0
    if code == EXIT_VIOLATIONS:
        return code
    return EXIT_ERROR if any(session.parse_errors for session in sessions) else code


# Outline, X-Ray, Or The Violation Report (Default / Receipt / Baseline Writer)
def _run_mode(
    options: CheckOptions,
    sessions: Sequence[runner.ScanSession],
    baseline: BaselineCounts | None,
    configured: dict[Path, BaselineCounts],
) -> int:
    if options.outline or options.xray:
        return _run_view(options, sessions[0])
    findings = _collect_findings(options, sessions)
    if options.write_baseline is not None:
        return _write_baseline(options, findings, sessions)
    filtered = _apply_baseline(options, findings, baseline, sessions, configured=configured)
    return _report(options, sessions, filtered)


# Print --outline Or --xray For The First Root (Always Exit 0)
def _run_view(options: CheckOptions, session: runner.ScanSession) -> int:
    coverage = check_output.coverage_of(session.targets, session.parsed, session.config)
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


# Every Group's Violations (Strict-Promoted), Each Tagged With Its Root When Several Ran
def _collect_findings(options: CheckOptions, sessions: Sequence[runner.ScanSession]) -> Findings:
    violations: list[Violation] = []
    roots: list[str] = []
    origins: list[Path] = []
    outcomes: list[ChangedOutcome] = []
    notices: list[str] = []
    invocation_dir = Path.cwd().resolve()
    scope = _changed_scope(options)
    for session in sessions:
        outcome = _session_outcome(options, session, scope)
        outcomes.append(outcome)
        violations.extend(outcome.violations)
        root_label = runner.relative_posix(session.config_root, invocation_dir)
        roots.extend([root_label] * len(outcome.violations))
        notices.extend(outcome.notices)
        origins.extend([session.config_root] * len(outcome.violations))
    multi_root = len(sessions) > 1
    diffed = options.changed_ref is not None
    return Findings(
        tuple(violations),
        tuple(roots) if multi_root else None,
        None,
        tuple(origins),
        sum(outcome.preexisting for outcome in outcomes) if diffed else None,
        tuple(notices),
        any(outcome.syntax_blocked for outcome in outcomes),
    )


# Under --changed: The Full Scan (Cross-File Rules Need Unchanged Files) By Config Root
def _changed_scope(options: CheckOptions) -> dict[Path, runner.ScanSession] | None:
    if options.changed_ref is None or options.refactor_plan:
        return None
    full, _error = runner.scan_grouped(options.paths, config_path=options.config_path)
    return {session.config_root: session for session in full}


# One Group's Violations (New Since The Ref Under --changed), Strict-Promoted When Asked
def _session_outcome(
    options: CheckOptions,
    session: runner.ScanSession,
    scope: dict[Path, runner.ScanSession] | None = None,
) -> ChangedOutcome:
    if options.changed_ref is None:
        outcome = ChangedOutcome(runner.evaluate_session(session), 0, (), False)
    else:
        full = (scope or {}).get(session.config_root, session)
        only = frozenset(Path(parsed.abs_path_str).resolve() for parsed in session.parsed)
        outcome = evaluate_changed(full, options.changed_ref, only=only)
    if not options.strict:
        return outcome
    return outcome._replace(violations=promote_strict(outcome.violations))


# Print The Receipt Or The Violation Report; Exit 1 Only When A block Finding Remains
def _report(
    options: CheckOptions, sessions: Sequence[runner.ScanSession], findings: Findings
) -> int:
    for notice in findings.notices:
        typer.echo(notice, err=True)
    if options.receipt:
        stats = _receipt_stats(options, sessions, findings)
        blocked = has_blocking(findings.violations) or findings.syntax_blocked
        typer.echo(_receipt_text(options, sessions, findings, stats, blocked=blocked))
    else:
        _print_violations(options, sessions, findings)
    blocked = has_blocking(findings.violations) or findings.syntax_blocked
    return EXIT_VIOLATIONS if blocked else EXIT_OK


# The Markdown Receipt, Or The JSON Receipt Document Under --json
def _receipt_text(
    options: CheckOptions,
    sessions: Sequence[runner.ScanSession],
    findings: Findings,
    stats: ReceiptStats,
    *,
    blocked: bool,
) -> str:
    if not options.as_json:
        return format_verification_receipt(stats, findings.violations)
    groups = [(session.parsed, session.config.boundaries.extra_io_imports) for session in sessions]
    payload = receipt_json_payload(stats, findings.violations, groups, blocked=blocked)
    return json.dumps(payload, indent=2)


# The Violation Report With Coverage And The Parsed Batch Pooled Over Every Group
def _print_violations(
    options: CheckOptions, sessions: Sequence[runner.ScanSession], findings: Findings
) -> None:
    coverages = []
    parsed: list[ParsedFile] = []
    for session in sessions:
        coverages.append(check_output.coverage_of(session.targets, session.parsed, session.config))
        parsed.extend(session.parsed)
    check_output.emit_violations(
        findings.violations,
        check_output.merge_coverage(coverages),
        as_json=options.as_json,
        changed_filter=options.changed_ref,
        baseline_suppressed=findings.suppressed,
        parsed=tuple(parsed),
        roots=findings.roots,
        preexisting=findings.preexisting,
    )


# Receipt Stats Plus The Balance Metric, Pooled Over Every Group (Each Group Keeps Its Bands)
def _receipt_stats(
    options: CheckOptions, sessions: Sequence[runner.ScanSession], findings: Findings
) -> ReceiptStats:
    stats = check_output.receipt_stats(
        sessions, changed_ref=options.changed_ref, suppressed=findings.suppressed
    )
    tally = merge_tallies(tally_balance(session.parsed, session.config) for session in sessions)
    return replace(stats, balance=balance_of(tally))


# Write The Baseline File, Paths Relative To The Invocation Base (Exit 0 Unless Write Fails)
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


# Filter Violations Through The Explicit Or Config Baseline (Matched On Base-Relative Paths)
def _apply_baseline(
    options: CheckOptions,
    findings: Findings,
    baseline: BaselineCounts | None,
    sessions: Sequence[runner.ScanSession],
    *,
    configured: dict[Path, BaselineCounts],
) -> Findings:
    if baseline is None or options.baseline_path is None:
        return _apply_configured_baselines(findings, sessions, configured)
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


# Filter Each Group's Violations Against Its Own Configured Baseline File
def _apply_configured_baselines(
    findings: Findings,
    sessions: Sequence[runner.ScanSession],
    configured: dict[Path, BaselineCounts],
) -> Findings:
    if not configured:
        return findings
    kept: list[int] = []
    suppressed = 0
    for session in sessions:
        indices = [
            index for index, origin in enumerate(findings.origins) if origin == session.config_root
        ]
        counts = configured.get(session.config_root)
        if counts is None:
            kept.extend(indices)
            continue
        group_violations = [findings.violations[index] for index in indices]
        group_origins = [findings.origins[index] for index in indices]
        rebased = rebase_paths(group_violations, group_origins, session.config_root.resolve())
        positions, count = unsuppressed_positions(rebased, counts)
        suppressed += count
        kept.extend(indices[position] for position in positions)
    kept.sort()
    roots = findings.roots
    return findings._replace(
        violations=tuple(findings.violations[position] for position in kept),
        roots=tuple(roots[position] for position in kept) if roots is not None else None,
        suppressed=suppressed,
        origins=tuple(findings.origins[position] for position in kept),
    )


# Baseline Counts Declared In Each Governing topdown.toml (Skipped On Explicit/Write/View Modes)
def _load_configured_baselines(
    options: CheckOptions, sessions: Sequence[runner.ScanSession]
) -> tuple[dict[Path, BaselineCounts], str | None]:
    if (
        options.baseline_path is not None
        or options.write_baseline is not None
        or options.outline
        or options.xray
    ):
        return {}, None
    found: dict[Path, BaselineCounts] = {}
    for session in sessions:
        if session.config.baseline is None:
            continue
        counts, error = load_config_baseline(session.config)
        if error is not None or counts is None:
            return {}, error or f"Invalid baseline file: {session.config.baseline}"
        found[session.config_root] = counts
    return found, None


# Baseline Counts When --baseline Was Given
def _load_optional_baseline(options: CheckOptions) -> tuple[BaselineCounts | None, str | None]:
    if options.baseline_path is None:
        return None, None
    counts, error = load_baseline(options.baseline_path)
    if error is not None or counts is None:
        return None, error or f"Invalid baseline file: {options.baseline_path}"
    return counts, None


# Emit Retired-Key Deprecation Notices Once Per Root (Never On JSON Output)
def _emit_retired_notices(options: CheckOptions, sessions: Sequence[runner.ScanSession]) -> None:
    if options.as_json:
        return
    notices = dict.fromkeys(
        tier_tag_removed_notice(session.config_root, options.config_path) for session in sessions
    )
    for notice in notices:
        if notice:
            typer.echo(notice, err=True)


# Print A Message To Stderr And Return The Error Exit Code
def _fail(message: str) -> int:
    typer.echo(message, err=True)
    return EXIT_ERROR
