"""Console rendering for `topdown check` modes (text/JSON violations, outline, x-ray)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict

import typer

from topdown.core.ir.parser_loader import SVELTE_GRAMMAR, GrammarInfo, grammar_info
from topdown.core.models import ParsedFile, Violation, format_rule_label
from topdown.core.report.coverage import CoverageStats, format_coverage_summary
from topdown.core.report.outline import outline_payload, render_outline_text
from topdown.core.report.xray import format_xray_text, xray_payload
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.discovery import ScanTargets
from topdown.shell.grammar_probe import probe_grammar_facts

SYNTAX_ERROR_SCOPE = "syntax-error"


# [L0] Print Violations As Text (stdout) With A Coverage Summary (stderr) Or As A JSON Envelope
def emit_violations(
    violations: Sequence[Violation],
    coverage: CoverageStats,
    *,
    as_json: bool,
    changed_filter: str | None = None,
    baseline_suppressed: int | None = None,
    parsed: Sequence[ParsedFile] = (),
) -> None:
    if as_json:
        envelope = _envelope(coverage, changed_filter, baseline_suppressed)
        envelope["violations"] = violation_rows(violations)
        envelope["parse_errors"] = [error for unit in parsed for error in unit.parse_errors]
        envelope["grammars"] = grammar_rows(grammars_for_scan(parsed))
        typer.echo(json.dumps(envelope, indent=2))
        return
    for entry in violations:
        label = format_rule_label(entry.rule, entry.category)
        suffix = " [warn]" if entry.level == "warn" else ""
        typer.echo(f"{entry.path}:{entry.line}: {label} {entry.message}{suffix}")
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


# [L3] Coverage Counts From The Scan Targets; Files With Parse Errors Count As Partial
def coverage_of(targets: ScanTargets, parsed: Sequence[ParsedFile] = ()) -> CoverageStats:
    resolved = {str(path.resolve()) for path in targets.files}
    failed = [item for item in parsed if item.parse_errors and item.abs_path_str in resolved]
    scopes = (*targets.partial_scopes, SYNTAX_ERROR_SCOPE) if failed else targets.partial_scopes
    # Svelte files are already counted as partial (script-only); count each file once
    extra = sum(1 for entry in failed if not is_svelte_path(entry.rel_posix_path))
    return CoverageStats(
        files_checked=len(targets.files),
        files_partial=targets.partial_files + extra,
        partial_scopes=scopes,
        files_excluded=targets.excluded_count,
        files_unsupported=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
    )


# [L2] Grammar Provenance For Every Language Present In The Scanned Files
def grammars_for_scan(parsed: Sequence[ParsedFile]) -> dict[str, GrammarInfo]:
    names = sorted({name for unit in parsed for name in _languages_of(unit)})
    facts = probe_grammar_facts()
    return {name: grammar_info(name, facts[name]) for name in names}


# [L3] JSON Map Of Grammar Provenance (`source` and `version`) By Language
def grammar_rows(grammars: Mapping[str, GrammarInfo]) -> dict[str, dict[str, str]]:
    return {
        lang: {"source": info.source, "version": info.version} for lang, info in grammars.items()
    }


# [L3] Grammar Names One Parsed File Needs (A Svelte Component also needs the svelte grammar)
def _languages_of(unit: ParsedFile) -> set[str]:
    names = {block.spec.name for block in unit.blocks}
    if is_svelte_path(unit.rel_posix_path):
        names.add(SVELTE_GRAMMAR)
    spec = spec_for_path(unit.rel_posix_path)
    if spec is not None:
        names.add(spec.name)
    return names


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
            "level": entry.level,
            "symbol": entry.symbol,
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
