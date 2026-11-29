"""`topdown report [--json] [PATH]`: the field report from `.topdown/events.jsonl`, the triage file
and a scan of PATH (shell: scan, files, output). Pure statistics live in `topdown.core.report`."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

import typer

from topdown.core.models import ParsedBlock, ParsedFile, RuleSpec
from topdown.core.report.fieldstats import FieldStats, RuleStats, compute_field_stats
from topdown.core.report.receipt import count_waivers
from topdown.core.report.triage import parse_triage_lines
from topdown.core.rule_levels import RuleValue, rule_level
from topdown.shell import runner
from topdown.shell.check_options import EXIT_ERROR, EXIT_OK
from topdown.shell.event_log import LOG_DIR, read_events
from topdown.shell.triage_cmd import TRIAGE_FILE

CODE_LINES_PER_KLOC = 1000


@dataclass(frozen=True)
class ReportOptions:
    path: Path
    as_json: bool


@dataclass(frozen=True)
class FieldReport:
    stats: FieldStats
    kloc: float


# [L0] Scan PATH, Read The Event Log And Triage File, Then Print The Field Report (Text Or --json)
def run_report(options: ReportOptions) -> int:
    if not options.path.exists():
        return _fail(f"Path not found: {options.path}")
    config, config_error = runner.load_effective_config(_start_dir(options.path), None)
    if config_error is not None:
        return _fail(config_error)
    sessions, scan_error = runner.scan_grouped([str(options.path)])
    if scan_error is not None:
        return _fail(scan_error)
    report = _field_report(Path(config.root_posix), sessions, config.rules.overrides)
    typer.echo(_render_json(report) if options.as_json else _render_text(report))
    return EXIT_OK


# [L1] The Field Report For One Repo: Event Log, Triage Lines, Scan Counts, Size, Waivers, Levels
def _field_report(
    root: Path, sessions: Sequence[runner.ScanSession], overrides: Mapping[str, RuleValue]
) -> FieldReport:
    events, _skipped_events = read_events(root)
    triage, _skipped_triage = parse_triage_lines(_read_triage_lines(root / LOG_DIR / TRIAGE_FILE))
    scan_counts = _scan_counts(sessions)
    files = _scanned_files(sessions)
    kloc = _kloc(files)
    stats = compute_field_stats(
        events=events,
        triage=triage,
        scan_counts=scan_counts,
        kloc=kloc,
        waivers=count_waivers(files),
        levels=_effective_levels(overrides, scan_counts),
    )
    return FieldReport(stats=stats, kloc=kloc)


# [L1] The Text Report: Header, Hook Line, One Row Per Active Rule, Then The Demotions
def _render_text(report: FieldReport) -> str:
    stats = report.stats
    lines = [
        f"Topdown field report ({stats.edits} edits, {report.kloc:.1f} kloc)",
        (
            f"block rate {_pct(stats.block_rate)} | hook ms median {stats.hook_ms_median} "
            f"p95 {stats.hook_ms_p95} | partial {stats.partials} | "
            f"waivers {stats.waivers_per_kloc:.1f}/kloc"
        ),
        *(_row_text(rule) for rule in _active_rules(stats.rules)),
        f"Demoted since defaults: {', '.join(stats.demoted_keys) or 'none'}",
    ]
    return "\n".join(lines)


# [L1] The JSON Report: The Same Fields As The Text, Rule Rows As Their RuleStats Fields
def _render_json(report: FieldReport) -> str:
    stats = report.stats
    document = {
        "edits": stats.edits,
        "kloc": report.kloc,
        "block_rate": stats.block_rate,
        "hook_ms": {"median": stats.hook_ms_median, "p95": stats.hook_ms_p95},
        "partials": stats.partials,
        "waivers_per_kloc": stats.waivers_per_kloc,
        "rules": [dict(zip(RuleStats._fields, rule)) for rule in _active_rules(stats.rules)],
        "demoted": list(stats.demoted_keys),
    }
    return json.dumps(document, indent=2)


# [L2] One Rule Row: Key, Level, Density, Triage Rates And Count, Repeat-block Share, Advice
def _row_text(rule: RuleStats) -> str:
    row = (
        f"{rule.key}  {rule.level}  {rule.per_kloc:.1f}/kloc  "
        f"fp {_pct(rule.fp_rate)} ({rule.triaged})  meh {_pct(rule.meh_rate)}  "
        f"repeat-block {_pct(rule.repeat_block_rate)}  {rule.recommendation}"
    )
    return row.rstrip()


# [L2] Findings Per Rule Key Across Every Scanned Group (Findings Already Carry Their Level)
def _scan_counts(sessions: Sequence[runner.ScanSession]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for session in sessions:
        for entry in runner.evaluate_session(session):
            counts[RuleSpec(entry.rule, entry.category).key] += 1
    return dict(counts)


# [L2] Every Parsed File Of Every Scanned Group, In Group Order
def _scanned_files(sessions: Sequence[runner.ScanSession]) -> tuple[ParsedFile, ...]:
    files: list[ParsedFile] = []
    for session in sessions:
        files.extend(session.parsed)
    return tuple(files)


# [L2] Code Kloc Of The Scanned Files (Zero Without Files, So Per-kloc Rates Stay Finite)
def _kloc(files: Sequence[ParsedFile]) -> float:
    blocks = chain.from_iterable(parsed.blocks for parsed in files)
    return sum(_block_code_lines(block) for block in blocks) / CODE_LINES_PER_KLOC


# [L2] Effective Level Of Every Key With A [rules] Value Or A Finding (Table Default When Unset)
def _effective_levels(
    overrides: Mapping[str, RuleValue], scan_counts: Mapping[str, int]
) -> dict[str, str]:
    return {key: _level_of(key, overrides) for key in {*overrides, *scan_counts}}


# [L3] Non-blank, Non-comment Lines Of One Block (The Same Count The init Manifest Uses)
def _block_code_lines(block: ParsedBlock) -> int:
    return sum(
        1
        for line_no, text in enumerate(block.raw_lines, start=1)
        if line_no not in block.comment_lines and text.strip()
    )


# [L3] One Key's Effective Level; rule_level takes RULE and category apart, so split the key
def _level_of(key: str, overrides: Mapping[str, RuleValue]) -> str:
    rule, _separator, category = key.partition("/")
    return rule_level(rule, category or None, overrides)


# [L3] Rule Rows To Show: Those With A Finding Or A Triage Verdict (Config-only Keys Are Left Out)
def _active_rules(rules: Sequence[RuleStats]) -> tuple[RuleStats, ...]:
    return tuple(rule for rule in rules if rule.findings >= 1 or rule.triaged >= 1)


# [L3] A Share As A One-decimal Percentage (n/a When Nothing Was Triaged Or Counted)
def _pct(share: float | None) -> str:
    return "n/a" if share is None else f"{share * 100:.1f}%"


# [L3] The Directory Whose Nearest topdown.toml Governs PATH (PATH itself, or its parent for a file)
def _start_dir(path: Path) -> Path:
    resolved = path.resolve()
    return resolved if resolved.is_dir() else resolved.parent


# [L3] A Triage File's Lines; Empty When It Does Not Exist Yet Or Cannot Be Read
def _read_triage_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


# [L3] Print A Message To stderr And Return The Usage/Internal Exit Code
def _fail(message: str) -> int:
    typer.echo(message, err=True)
    return EXIT_ERROR
