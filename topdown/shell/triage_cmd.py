"""`topdown triage [--sample N] [--rule KEY] [--seed S] [PATH]`: append sampled findings to
`.topdown/triage.jsonl` for a reviewer to set verdict tp, fp or meh (shell: scan, files, output)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import typer

from topdown.core.report.triage import (
    TriageCandidate,
    candidate_from_violation,
    candidates_from_events,
    existing_identities,
    parse_triage_lines,
    sample_candidates,
    snippet_around,
    triage_record,
    verdict_counts,
)
from topdown.shell import runner
from topdown.shell.check_options import EXIT_ERROR, EXIT_OK
from topdown.shell.event_log import LOG_DIR, append_log_lines, read_events
from topdown.shell.log_root import log_root

TRIAGE_FILE = "triage.jsonl"


@dataclass(frozen=True)
class TriageOptions:
    path: Path
    sample: int
    rule: str | None
    seed: int
    scan_path: bool = False


# [entry] Sample Findings (Fresh Scan When PATH Is Passed, Else Event Log Then Scan) And Append
def run_triage(options: TriageOptions) -> int:
    usage_error = _usage_error(options)
    if usage_error is not None:
        return _fail(usage_error)
    # The nearest topdown.toml governs PATH itself, or its parent when PATH is a file.
    resolved = options.path.resolve()
    start = resolved if resolved.is_dir() else resolved.parent
    config, config_error = runner.load_effective_config(start, None)
    if config_error is not None:
        return _fail(config_error)
    root = log_root(config, start)
    snippets, scan_error = _candidate_snippets(root, options.path, scan_path=options.scan_path)
    if scan_error is not None:
        return _fail(scan_error)
    triage_text = _read_source(root / LOG_DIR / TRIAGE_FILE)
    judged, _skipped = parse_triage_lines(triage_text.splitlines())
    picked = sample_candidates(
        tuple(snippets),
        existing=existing_identities(judged),
        per_key=options.sample,
        rule=options.rule,
        seed=options.seed,
        verdicts_per_rule=verdict_counts(judged),
    )
    lines = [json.dumps(triage_record(item, snippets[item])) for item in picked]
    write_error = append_log_lines(root, TRIAGE_FILE, lines)
    if write_error is not None:
        return _fail(f"Topdown triage: triage file not written ({write_error}).")
    typer.echo(
        f'Added {len(picked)} findings to {LOG_DIR}/{TRIAGE_FILE}; set "verdict" to tp, fp or meh.'
    )
    return EXIT_OK


# Usage Problems Reported As Exit 2: A Sample Below 1, Or A PATH That Does Not Exist
def _usage_error(options: TriageOptions) -> str | None:
    if options.sample < 1:
        return "Topdown triage: --sample needs a whole number of at least 1."
    if not options.path.exists():
        return f"Path not found: {options.path}"
    return None


# Each Candidate With Its Snippet: A Fresh Scan When PATH Was Passed, Else Log Then Scan
def _candidate_snippets(
    root: Path, path: Path, *, scan_path: bool
) -> tuple[dict[TriageCandidate, str], str | None]:
    if not scan_path:
        logged = _logged_snippets(root)
        if logged:
            return logged, None
    sessions, error = runner.scan_grouped([str(path)])
    if error is not None:
        return {}, error
    return _scanned_snippets(sessions), None


# Snippets For The Findings The Event Log Lists (Each Source File Is Read Once)
def _logged_snippets(root: Path) -> dict[TriageCandidate, str]:
    events, _skipped = read_events(root)
    sources: dict[str, str] = {}
    snippets: dict[TriageCandidate, str] = {}
    for candidate in candidates_from_events(events):
        if candidate.path not in sources:
            sources[candidate.path] = _read_source(root / candidate.path)
        snippets.setdefault(candidate, snippet_around(sources[candidate.path], candidate.line))
    return snippets


# Snippets For Every Violation Of Every Scanned Group, Read From That Group's Own Source
def _scanned_snippets(sessions: Sequence[runner.ScanSession]) -> dict[TriageCandidate, str]:
    snippets: dict[TriageCandidate, str] = {}
    for session in sessions:
        sources = {parsed.rel_posix_path: parsed.raw_source for parsed in session.parsed}
        for violation in runner.evaluate_session(session):
            candidate = candidate_from_violation(violation)
            source = sources.get(violation.path, "")
            snippets.setdefault(candidate, snippet_around(source, violation.line))
    return snippets


# A File's Text For Snippets; Empty When It Cannot Be Read Or Does Not Exist
def _read_source(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# Print A Message To stderr And Return The Usage/Internal Exit Code
def _fail(message: str) -> int:
    typer.echo(message, err=True)
    return EXIT_ERROR
