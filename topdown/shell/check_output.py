"""Console rendering for `topdown check` modes (text/JSON violations, outline, x-ray)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from typing import NamedTuple

import typer

from topdown.core.config import TopdownConfig
from topdown.core.config_overrides import config_for_path
from topdown.core.ir.parser_loader import (
    SVELTE_GRAMMAR,
    UNAVAILABLE_MARK,
    GrammarInfo,
    grammar_info,
)
from topdown.core.models import CcHotspot, ParsedFile, Violation, format_rule_label
from topdown.core.report.coverage import CoverageStats, FindingCounts, format_coverage_summary
from topdown.core.report.order_group import group_by_caller
from topdown.core.report.outline import outline_payload, render_outline_text
from topdown.core.report.receipt import ReceiptStats, count_waivers
from topdown.core.report.schema import SCHEMA_VERSION
from topdown.core.report.surface import FileSurface, collect_file_surface
from topdown.core.report.xray import format_xray_text, xray_payload
from topdown.core.rules.canon02_boundaries import count_unchecked_imports
from topdown.core.rules.canon05_flow import collect_cc_hotspots
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.discovery import ScanTargets
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.runner import ScanSession

SYNTAX_ERROR_SCOPE = "syntax-error"
GRAMMAR_UNAVAILABLE_SCOPE = "grammar-unavailable"


class _Row(NamedTuple):
    """One finding ready to print: its path as shown, its governing root, and the violation."""

    shown: str
    root: str | None
    violation: Violation


# [entry] Print Violations As Text (stdout) With A Coverage Summary (stderr) Or As A JSON Envelope
def emit_violations(
    violations: Sequence[Violation],
    coverage: CoverageStats,
    *,
    as_json: bool,
    changed_filter: str | None = None,
    baseline_suppressed: int | None = None,
    parsed: Sequence[ParsedFile] = (),
    roots: Sequence[str] | None = None,
    preexisting: int | None = None,
) -> None:
    rows = _ordered_rows(violations, roots)
    if as_json:
        envelope = _envelope(coverage, changed_filter, baseline_suppressed)
        if preexisting is not None:
            envelope["since"] = changed_filter
            envelope["preexisting"] = preexisting
        envelope["violations"] = violation_rows(rows)
        envelope["parse_errors"] = _parse_errors_of(parsed)
        envelope["grammars"] = grammar_rows(grammars_for_scan(parsed))
        typer.echo(json.dumps(envelope, indent=2))
        return
    printed = [replace(row.violation, path=row.shown) for row in rows]
    for line in group_by_caller(printed, render=_text_line):
        typer.echo(line)
    summary = format_coverage_summary(
        coverage,
        counts=FindingCounts(
            sum(1 for entry in violations if entry.level == "block"),
            sum(1 for entry in violations if entry.level != "block"),
        ),
        changed_filter=changed_filter,
        baseline_suppressed=baseline_suppressed,
    )
    typer.echo(summary, err=True)
    if preexisting:
        typer.echo(
            f"{preexisting} pre-existing finding(s) hidden (new since {changed_filter} only)",
            err=True,
        )


# `path:line: [RULE/cat] message [warn]` For One Finding, Its Path As Printed
def _text_line(entry: Violation) -> str:
    label = format_rule_label(entry.rule, entry.category)
    suffix = " [warn]" if entry.level == "warn" else ""
    return f"{entry.path}:{entry.line}: {label} {entry.message}{suffix}"


# Findings With Their Printed Path And Root, Ordered By Printed Path Then Line
def _ordered_rows(violations: Sequence[Violation], roots: Sequence[str] | None) -> list[_Row]:
    labels: Sequence[str | None] = roots if roots is not None else [None] * len(violations)
    rows = [
        _Row(_printed_path(entry.path, label), label, entry)
        for entry, label in zip(violations, labels, strict=True)
    ]
    return sorted(rows, key=lambda row: (row.shown, row.violation.line))


# Path As Printed: Prefixed With Its Governing Root Dir Only When Several Roots Ran
def _printed_path(path: str, root: str | None) -> str:
    if root is None or root == ".":
        return path
    return f"{root}/{path}"


# Parse Errors Of Every Parsed File, In Scan Order
def _parse_errors_of(parsed: Sequence[ParsedFile]) -> list[str]:
    errors: list[str] = []
    for unit in parsed:
        errors.extend(unit.parse_errors)
    return errors


# [entry] Print `--outline` Output (JSON envelope or text blocks) Plus The Coverage Summary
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
        typer.echo(json.dumps({"schema_version": SCHEMA_VERSION, "files": rows}, indent=2))
    elif pairs:
        typer.echo("\n".join(render_outline_text(parsed, label) for parsed, label in pairs))
    typer.echo(format_coverage_summary(coverage, changed_filter=changed_filter), err=True)


# [entry] Print `--xray` Output (JSON envelope or text) Plus The Coverage Summary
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


# [entry] Receipt Inputs Summed Over Every Scan Group (Files, Waivers, Boundaries, Surfaces,
# Hotspots)
def receipt_stats(
    sessions: Sequence[ScanSession], *, changed_ref: str | None, suppressed: int | None
) -> ReceiptStats:
    return ReceiptStats(
        files_checked=sum(len(session.targets.files) for session in sessions),
        waivers=sum(count_waivers(session.parsed) for session in sessions),
        boundaries_enabled=_boundaries_enabled(sessions),
        pure_dirs_count=sum(len(session.config.boundaries.pure_dirs) for session in sessions),
        coverage=merge_coverage(
            [coverage_of(session.targets, session.parsed, session.config) for session in sessions]
        ),
        changed_filter=changed_ref,
        surfaces=_surfaces_of(sessions),
        cc_hotspots=_hotspots_of(sessions),
        baseline_suppressed=suppressed,
        parse_errors=_session_parse_errors(sessions),
    )


# Whether Any Scan Group's Config Turns Boundary Checks On
def _boundaries_enabled(sessions: Sequence[ScanSession]) -> bool:
    return any(
        bool(session.config.boundaries.pure_dirs) or session.config.boundaries.exhaustive_dirs
        for session in sessions
    )


# File Surfaces Of Every Scan Group's Parsed Files
def _surfaces_of(sessions: Sequence[ScanSession]) -> tuple[FileSurface, ...]:
    surfaces: list[FileSurface] = []
    for session in sessions:
        for parsed in session.parsed:
            surfaces.append(collect_file_surface(parsed, session.config))
    return tuple(surfaces)


# CC Hotspots Of Every Scan Group Whose Complexity Mode Is Not off
def _hotspots_of(sessions: Sequence[ScanSession]) -> tuple[CcHotspot, ...]:
    spots: list[CcHotspot] = []
    for session in sessions:
        if session.config.thresholds.complexity_mode == "off":
            continue
        for parsed in session.parsed:
            config = config_for_path(session.config, parsed.rel_posix_path)
            spots.extend(collect_cc_hotspots(parsed, config))
    return tuple(spots)


# Parse Errors Of Every Scan Group, In Scan Order
def _session_parse_errors(sessions: Sequence[ScanSession]) -> tuple[str, ...]:
    errors: list[str] = []
    for session in sessions:
        errors.extend(session.parse_errors)
    return tuple(errors)


# Coverage Counts From The Scan Targets; Files With Parse Errors Count As Partial
def coverage_of(
    targets: ScanTargets,
    parsed: Sequence[ParsedFile] = (),
    config: TopdownConfig | None = None,
) -> CoverageStats:
    resolved = {str(path.resolve()) for path in targets.files}
    failed = [item for item in parsed if item.parse_errors and item.abs_path_str in resolved]
    gaps = [entry for entry in failed if _grammar_gap(entry)]
    syntax = [entry for entry in failed if not _grammar_gap(entry)]
    scopes = (
        *targets.partial_scopes,
        *([SYNTAX_ERROR_SCOPE] if syntax else []),
        *([GRAMMAR_UNAVAILABLE_SCOPE] if gaps else []),
    )
    # Svelte files are already counted as partial (script-only); count each file once
    extra = sum(1 for entry in failed if not is_svelte_path(entry.rel_posix_path))
    return CoverageStats(
        files_checked=len(targets.files),
        files_partial=targets.partial_files + extra,
        partial_scopes=scopes,
        files_excluded=targets.excluded_count,
        files_unsupported=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
        imports_unchecked=_unchecked_imports(parsed, config),
    )


# Imports The shell-import Rule Could Not Tell Apart, Over The Files It Judges
def _unchecked_imports(parsed: Sequence[ParsedFile], config: TopdownConfig | None) -> int:
    if config is None:
        return 0
    return sum(
        count_unchecked_imports(item, config_for_path(config, item.rel_posix_path))
        for item in parsed
    )


# A File Whose Every Parse Note Is A Missing Grammar, Not A Syntax Error
def _grammar_gap(entry: ParsedFile) -> bool:
    return all(UNAVAILABLE_MARK in note for note in entry.parse_errors)


# Grammar Provenance For Every Language Present In The Scanned Files
def grammars_for_scan(parsed: Sequence[ParsedFile]) -> dict[str, GrammarInfo]:
    names: set[str] = set()
    for unit in parsed:
        names.update(_languages_of(unit))
    facts = probe_grammar_facts()
    return {name: grammar_info(name, facts[name]) for name in sorted(names)}


# JSON Map Of Grammar Provenance (`source` and `version`) By Language
def grammar_rows(grammars: Mapping[str, GrammarInfo]) -> dict[str, dict[str, str]]:
    return {
        lang: {"source": info.source, "version": info.version} for lang, info in grammars.items()
    }


# Grammar Names One Parsed File Needs (A Svelte Component also needs the svelte grammar)
def _languages_of(unit: ParsedFile) -> set[str]:
    names = {block.spec.name for block in unit.blocks}
    if is_svelte_path(unit.rel_posix_path):
        names.add(SVELTE_GRAMMAR)
    spec = spec_for_path(unit.rel_posix_path)
    if spec is not None:
        names.add(spec.name)
    return names


# Run-Level Coverage: Each Scan Group's CoverageStats Summed Into One
def merge_coverage(parts: Sequence[CoverageStats]) -> CoverageStats:
    scopes: dict[str, None] = {}
    extensions: set[str] = set()
    for part in parts:
        for scope in part.partial_scopes:
            scopes[scope] = None
        extensions.update(part.unsupported_extensions)
    return CoverageStats(
        files_checked=sum(part.files_checked for part in parts),
        files_partial=sum(part.files_partial for part in parts),
        partial_scopes=tuple(scopes),
        files_excluded=sum(part.files_excluded for part in parts),
        files_unsupported=sum(part.files_unsupported for part in parts),
        unsupported_extensions=tuple(sorted(extensions)),
        imports_unchecked=sum(part.imports_unchecked for part in parts),
    )


# JSON Rows For Violations (Stable Keys); A "root" Key Appears Only In Multi-Root Runs
def violation_rows(rows: Sequence[_Row]) -> list[dict[str, object]]:
    return [_violation_row(row) for row in rows]


# One JSON Row: Path Relative To Its Governing Root, Plus That Root When Several Ran
def _violation_row(row: _Row) -> dict[str, object]:
    entry = row.violation
    body: dict[str, object] = {
        "path": entry.path,
        "line": entry.line,
        "rule": entry.rule,
        "category": entry.category,
        "message": entry.message,
        "confidence": entry.confidence,
        "level": entry.level,
        "symbol": entry.symbol,
    }
    if row.root is not None:
        body["root"] = row.root
    return body


# Envelope Header Shared By JSON Modes: schema_version, backend, coverage, optional filters
def _envelope(
    coverage: CoverageStats, changed_filter: str | None, baseline_suppressed: int | None
) -> dict[str, object]:
    envelope: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "backend": "tree-sitter",
        "coverage": asdict(coverage),
    }
    if changed_filter is not None:
        envelope["changed_filter"] = changed_filter
    if baseline_suppressed is not None:
        envelope["baseline_suppressed"] = baseline_suppressed
    return envelope
