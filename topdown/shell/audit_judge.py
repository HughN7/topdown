"""Fresh judging for the audit: parse texts in memory and run the normal rule pipeline.

Nothing here reads or writes the stop, skeleton or verdict caches, the stop state or the event log:
the only inputs are the texts and configs passed in.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path

from topdown.core.audit.models import NotCovered, WaiverSighting
from topdown.core.config import TopdownConfig
from topdown.core.config_tighten import stricter_findings
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.unit_symbols import symbol_for_line, unit_spans
from topdown.core.models import ParsedBlock, ParsedFile, Violation
from topdown.core.report.waiver_gate import waiver_key
from topdown.core.testing_scope import is_test_path
from topdown.shell.discovery import ScanTargets
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_basis import is_excluded
from topdown.shell.hook_diff import gate_violations
from topdown.shell.runner import ScanSession, evaluate_session


# [L0] Parse Each Text Under Its Repo-Relative Path (In Memory, Nothing Cached)
def parse_texts(root: Path, texts: Mapping[str, str]) -> dict[str, ParsedFile]:
    facts = probe_grammar_facts()
    return {
        rel: build_parsed_file(text, rel, str(root / rel), facts) for rel, text in texts.items()
    }


# [L0] Findings Under Every Config, The Stricter Of Them Per File (Hooks' Tighten-Only Rule)
def judge_parsed(
    root: Path, parsed: Mapping[str, ParsedFile], configs: Sequence[TopdownConfig]
) -> tuple[Violation, ...]:
    merged: dict[str, tuple[Violation, ...]] = {}
    for config in _distinct(configs):
        for path, found in _findings_by_path(root, parsed, config).items():
            merged[path] = stricter_findings(found, merged.get(path, ()))
    ordered: list[Violation] = []
    for path in sorted(merged):
        ordered.extend(merged[path])
    return tuple(ordered)


# [L3] Configs Without Repeats, In Order (An Unchanged Config Is Judged Once)
def _distinct(configs: Sequence[TopdownConfig]) -> list[TopdownConfig]:
    unique: list[TopdownConfig] = []
    for config in configs:
        if config not in unique:
            unique.append(config)
    return unique


# [L2] One Config's Gated Findings For Every File It Does Not Exclude, Grouped By Path
def _findings_by_path(
    root: Path, parsed: Mapping[str, ParsedFile], config: TopdownConfig
) -> dict[str, tuple[Violation, ...]]:
    kept = tuple(item for rel, item in parsed.items() if not is_excluded(rel, config))
    session = ScanSession(config, root, ScanTargets(()), kept)
    grouped: dict[str, list[Violation]] = defaultdict(list)
    for entry in gate_violations(evaluate_session(session), config):
        grouped[entry.path].append(entry)
    return {path: tuple(found) for path, found in grouped.items()}


# [L0] Every Waiver Directive In The Parsed Files With The Symbol It Sits In
def waiver_sightings(
    parsed: Mapping[str, ParsedFile], config: TopdownConfig | None = None
) -> list[WaiverSighting]:
    sightings: list[WaiverSighting] = []
    for rel, item in parsed.items():
        lines = item.raw_source.split("\n")
        for block in item.blocks:
            sightings += _block_sightings(rel, block, lines, config)
    return sightings


# [L2] The Waiver Sightings Of One Block (Directive Line, Key And Enclosing Symbol)
def _block_sightings(
    rel: str, block: ParsedBlock, lines: Sequence[str], config: TopdownConfig | None
) -> list[WaiverSighting]:
    spans = unit_spans(block, None if config is None else is_test_path(block.file_path, config))
    found: list[WaiverSighting] = []
    for line in sorted(block.directives):
        key = waiver_key(lines[line - 1]) if line <= len(lines) else None
        if key is not None:
            found.append(WaiverSighting(rel, line, key, symbol_for_line(spans, line)))
    return found


# [L0] Judged Files That Parsed Only Partly, As Not-Covered Entries
def partial_parse_entries(parsed: Mapping[str, ParsedFile]) -> list[NotCovered]:
    return [
        NotCovered(rel, f"parsed only partly: {item.parse_errors[0]}")
        for rel, item in parsed.items()
        if item.parse_errors
    ]
