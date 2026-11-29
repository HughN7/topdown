"""Differential hook verdict: which findings of an edit are new against HEAD (spec 7.1.1, 11.1)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.unit_symbols import unit_spans
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.diff_findings import (
    HookVerdict,
    new_findings,
    touched_findings,
    unit_fingerprints,
)
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule, evaluate_parsed_file
from topdown.shell.git import HeadBlob, diff_hunks, head_blob
from topdown.shell.grammar_probe import probe_grammar_facts

BOUNDARY_RULE = "CANON-02"
NOT_GIT_NOTICE = "Topdown hook: {name} is not in a git repository; blocking on all findings."
HeadState = tuple[tuple[Violation, ...], dict[str, str]]


# [L0] Split An Edit's Findings Into Blocking, Context And Pre-Existing Using HEAD As The Baseline
def judge_edit(
    target: Path,
    parsed: ParsedFile,
    current: Sequence[Violation],
    config: TopdownConfig,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
) -> HookVerdict:
    gated = tuple(gate_violations(current, config))
    if config.hook.block_on == "all":
        return _verdict(gated, 0, ())
    blob = head_blob(target)
    if blob.status == "not-git":
        notices = (NOT_GIT_NOTICE.format(name=target.name),) if gated else ()
        return _verdict(gated, 0, notices)
    head_found, head_prints = _head_state(
        blob, parsed, config, block_rules=block_rules, file_rules=file_rules
    )
    reported = new_findings(
        gated,
        head_found,
        current_prints=unit_fingerprints(parsed),
        head_prints=head_prints,
    )
    if config.hook.block_on == "touched":
        reported = _union_in_order(gated, reported, _touched(target, parsed, gated))
    return _verdict(reported, len(gated) - len(reported), ())


# [L1] Findings In Units Whose Span Meets A Changed Hunk (A Deletion Anchors At Its Point)
def _touched(target: Path, parsed: ParsedFile, gated: Sequence[Violation]) -> tuple[Violation, ...]:
    spans = tuple(span for block in parsed.blocks for span in unit_spans(block))
    return touched_findings(gated, spans, diff_hunks(target))


# [L3] Findings From The Current List, In Its Order, That Belong To Any Group (Matched By Identity)
def _union_in_order(
    current: Sequence[Violation], *groups: Sequence[Violation]
) -> tuple[Violation, ...]:
    chosen = {id(entry) for group in groups for entry in group}
    return tuple(entry for entry in current if id(entry) in chosen)


# [L1] Findings And Unit Fingerprints Of The HEAD Text; Empty When HEAD Has No Text For The File
def _head_state(
    blob: HeadBlob,
    parsed: ParsedFile,
    config: TopdownConfig,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None,
    file_rules: Sequence[FileRule] | None,
) -> HeadState:
    if blob.status != "tracked":
        return (), {}
    head_parsed = build_parsed_file(
        blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
    )
    if not head_parsed.blocks:
        return (), {}
    found = evaluate_parsed_file(
        head_parsed, config, block_rules=block_rules, file_rules=file_rules
    )
    return tuple(gate_violations(found, config)), unit_fingerprints(head_parsed)


# [L3] Blocking Is Every block Finding; Context Is The warn Findings; The Rest Is Pre-Existing
def _verdict(fresh: Sequence[Violation], preexisting: int, notices: tuple[str, ...]) -> HookVerdict:
    blocking = tuple(entry for entry in fresh if entry.level == "block")
    context = tuple(entry for entry in fresh if entry.level == "warn")
    return HookVerdict(blocking, context, notices, preexisting)


# [L3] Drop CANON-02 Findings Unless Boundaries Were Declared (pure_dirs or exhaustive_dirs)
def gate_violations(violations: Sequence[Violation], config: TopdownConfig) -> list[Violation]:
    boundaries = config.boundaries
    if bool(boundaries.pure_dirs) or boundaries.exhaustive_dirs:
        return list(violations)
    return [entry for entry in violations if entry.rule != BOUNDARY_RULE]
