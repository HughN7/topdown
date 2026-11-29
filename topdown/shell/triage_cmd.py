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

TRIAGE_FILE = "triage.jsonl"


@dataclass(frozen=True)
class TriageOptions:
    path: Path
    sample: int
    rule: str | None
    seed: int


# [L0] Sample Findings (The Event Log's, Else A Fresh Scan Of PATH) And Append Unjudged Records
def run_triage(options: TriageOptions) -> int:
    usage_error = _usage_error(options)
    if usage_error is not None:
        return _fail(usage_error)
    config, config_error = runner.load_effective_config(_start_dir(options.path), None)
    if config_error is not None:
        return _fail(config_error)
    root = Path(config.root_posix)
    snippets, scan_error = _candidate_snippets(root, options.path)
    if scan_error is not None:
        return _fail(scan_error)
    judged, _skipped = parse_triage_lines(_read_lines(root / LOG_DIR / TRIAGE_FILE))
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


# [L3] Usage Problems Reported As Exit 2: A Sample Below 1, Or A PATH That Does Not Exist
def _usage_error(options: TriageOptions) -> str | None:
    if options.sample < 1:
        return "Topdown triage: --sample needs a whole number of at least 1."
    if not options.path.exists():
        return f"Path not found: {options.path}"
    return None


# [L3] The Directory Whose Nearest topdown.toml Governs PATH (PATH itself, or its parent for a file)
def _start_dir(path: Path) -> Path:
    resolved = path.resolve()
    return resolved if resolved.is_dir() else resolved.parent


# [L1] Each Candidate With Its Snippet: The Event Log's Findings, Else A Fresh Scan Of PATH
def _candidate_snippets(root: Path, path: Path) -> tuple[dict[TriageCandidate, str], str | None]:
    logged = _logged_snippets(root)
    if logged:
        return logged, None
    sessions, error = runner.scan_grouped([str(path)])
    if error is not None:
        return {}, error
    return _scanned_snippets(sessions), None


# [L2] Snippets For The Findings The Event Log Lists (Each Source File Is Read Once)
def _logged_snippets(root: Path) -> dict[TriageCandidate, str]:
    events, _skipped = read_events(root)
    sources: dict[str, str] = {}
    snippets: dict[TriageCandidate, str] = {}
    for candidate in candidates_from_events(events):
        if candidate.path not in sources:
            sources[candidate.path] = _read_source(root / candidate.path)
        snippets.setdefault(candidate, snippet_around(sources[candidate.path], candidate.line))
    return snippets


# [L2] Snippets For Every Violation Of Every Scanned Group, Read From That Group's Own Source
def _scanned_snippets(sessions: Sequence[runner.ScanSession]) -> dict[TriageCandidate, str]:
    snippets: dict[TriageCandidate, str] = {}
    for session in sessions:
        sources = {parsed.rel_posix_path: parsed.raw_source for parsed in session.parsed}
        for violation in runner.evaluate_session(session):
            candidate = candidate_from_violation(violation)
            source = sources.get(violation.path, "")
            snippets.setdefault(candidate, snippet_around(source, violation.line))
    return snippets


# [L2] A Triage File's Lines; Empty When It Does Not Exist Yet
def _read_lines(path: Path) -> list[str]:
    return _read_source(path).splitlines()


# [L3] A File's Text For Snippets; Empty When It Cannot Be Read Or Does Not Exist
def _read_source(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# [L3] Print A Message To stderr And Return The Usage/Internal Exit Code
def _fail(message: str) -> int:
    typer.echo(message, err=True)
    return EXIT_ERROR
