"""Console rendering for `topdown check` modes (text/JSON violations, outline, x-ray)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict

import typer

from topdown.core.models import ParsedFile, Violation, format_rule_label
from topdown.core.report.coverage import CoverageStats, format_coverage_summary
from topdown.core.report.outline import outline_payload, render_outline_text
from topdown.core.report.xray import format_xray_text, xray_payload
from topdown.shell.discovery import ScanTargets


# [L0] Print Violations As Text (stdout) With A Coverage Summary (stderr) Or As A JSON Envelope
def emit_violations(
    violations: Sequence[Violation],
    coverage: CoverageStats,
    *,
    as_json: bool,
    changed_filter: str | None = None,
    baseline_suppressed: int | None = None,
) -> None:
    if as_json:
        envelope = _envelope(coverage, changed_filter, baseline_suppressed)
        envelope["violations"] = violation_rows(violations)
        typer.echo(json.dumps(envelope, indent=2))
        return
    for entry in violations:
        label = format_rule_label(entry.rule, entry.category)
        typer.echo(f"{entry.path}:{entry.line}: {label} {entry.message}")
    summary = format_coverage_summary(
        coverage,
        violation_count=len(violations),
        changed_filter=changed_filter,
        baseline_suppressed=baseline_suppressed,
    )
    typer.echo(summary, err=True)


# [L0] Print `--outline` Output (JSON array or text blocks) Plus The Coverage Summary
def emit_outline(
    parsed_files: Sequence[ParsedFile],
    labels: Sequence[str],
    coverage: CoverageStats,
    *,
    as_json: bool,
    changed_filter: str | None,
) -> None:
    pairs = tuple(zip(parsed_files, labels, strict=True))
    if as_json:
        rows = [outline_payload(parsed, label) for parsed, label in pairs]
        typer.echo(json.dumps(rows, indent=2))
    elif pairs:
        typer.echo("\n".join(render_outline_text(parsed, label) for parsed, label in pairs))
    typer.echo(format_coverage_summary(coverage, changed_filter=changed_filter), err=True)


# [L0] Print `--xray` Output (JSON envelope or text) Plus The Coverage Summary
def emit_xray(
    parsed_files: Sequence[ParsedFile],
    coverage: CoverageStats,
    *,
    extra_io_imports: tuple[str, ...],
    as_json: bool,
    changed_filter: str | None,
) -> None:
    files = [xray_payload(parsed, extra_io_imports=extra_io_imports) for parsed in parsed_files]
    if as_json:
        envelope = _envelope(coverage, changed_filter, None)
        envelope["files"] = files
        typer.echo(json.dumps(envelope, indent=2))
        return
    if files:
        typer.echo(format_xray_text(files))
    typer.echo(format_coverage_summary(coverage, changed_filter=changed_filter), err=True)


# [L3] Coverage Counts From The Discovered Scan Targets
def coverage_of(targets: ScanTargets) -> CoverageStats:
    return CoverageStats(
        files_checked=len(targets.files),
        files_partial=targets.partial_files,
        partial_scopes=targets.partial_scopes,
        files_excluded=targets.excluded_count,
        files_unsupported=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
    )


# [L3] JSON Rows For Violations (Stable Keys)
def violation_rows(violations: Sequence[Violation]) -> list[dict[str, object]]:
    return [
        {
            "path": entry.path,
            "line": entry.line,
            "rule": entry.rule,
            "category": entry.category,
            "message": entry.message,
            "confidence": entry.confidence,
        }
        for entry in violations
    ]


# [L3] Envelope Header Shared By JSON Modes: backend, coverage, optional filters
def _envelope(
    coverage: CoverageStats, changed_filter: str | None, baseline_suppressed: int | None
) -> dict[str, object]:
    envelope: dict[str, object] = {"backend": "tree-sitter", "coverage": asdict(coverage)}
    if changed_filter is not None:
        envelope["changed_filter"] = changed_filter
    if baseline_suppressed is not None:
        envelope["baseline_suppressed"] = baseline_suppressed
    return envelope
