"""Differential hook verdict: which findings of an edit are new against HEAD (spec 7.1.1, 11.1)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from time import monotonic

from topdown.core.config import TopdownConfig
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.unit_symbols import unit_spans
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.diff_findings import (
    HookVerdict,
    callers_by_symbol,
    inherit_split_levels,
    new_findings,
    touched_findings,
    unit_fingerprints,
)
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule, evaluate_parsed_file
from topdown.shell.git import HeadBlob, diff_hunks, head_blob
from topdown.shell.grammar_probe import probe_grammar_facts

BOUNDARY_RULE = "CANON-02"
FRAGMENT_RULE = "LLM-01"
NOT_GIT_NOTICE = "Topdown hook: {name} is not in a git repository; blocking on all findings."
HEAD_PHASE = "HEAD comparison"
DEGRADED_NOTICE = (
    "partial check of {path}: time budget exceeded; skipped: {phase}. "
    "Findings below are not proven new."
)
SYNTAX_MARK = "syntax error in"
SYNTAX_LINE = re.compile(r":(\d+): syntax error in")
HEAD_ERROR_NOTICE = (
    "partial check of {path}: git could not read the HEAD version; "
    "findings below are not proven new."
)
SYNTAX_BLOCK_NOTICE = "syntax error at {path}:{line} introduced by this edit"
SYNTAX_OLD_NOTICE = (
    "could not fully check {path}: pre-existing syntax error at line {line}; "
    "rules ran on a partial tree"
)
SYNTAX_UNKNOWN_NOTICE = (
    "could not fully check {path}: syntax error at line {line} and the HEAD version is "
    "unavailable; rules ran on a partial tree"
)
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
    deadline: Deadline | None = None,
) -> HookVerdict:
    gated = tuple(gate_violations(current, config))
    if config.hook.block_on == "all":
        return _verdict(gated, 0, ())
    blob = head_blob(target)
    if blob.status == "not-git":
        notices = (NOT_GIT_NOTICE.format(name=target.name),) if gated else ()
        return _verdict(gated, 0, notices)
    if blob.status == "error":
        return _head_skipped_verdict(gated, HEAD_ERROR_NOTICE.format(path=target))
    if _budget_spent(deadline):
        return _head_skipped_verdict(gated, DEGRADED_NOTICE.format(path=target, phase=HEAD_PHASE))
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
        touched = _touched(target, parsed, gated, blob.rename_from)
        reported = _union_in_order(gated, reported, touched)
    reported = inherit_split_levels(
        reported,
        head_found,
        callers=_caller_map(reported, parsed),
        head_symbols=frozenset(head_prints),
    )
    return _verdict(reported, len(gated) - len(reported), ())


# [L0] Fold Syntax Errors Into The Verdict: Introduced By This Edit Blocks, Old Ones Are Notices
def with_syntax_verdict(
    verdict: HookVerdict, target: Path, parsed: ParsedFile, deadline: Deadline | None = None
) -> HookVerdict:
    notes = [note for note in parsed.parse_errors if SYNTAX_MARK in note]
    if not notes:
        return verdict
    path, line = parsed.rel_posix_path, _syntax_line(notes[0])
    blob = head_blob(target)
    if blob.status == "error" or _budget_spent(deadline):
        notice = SYNTAX_UNKNOWN_NOTICE.format(path=path, line=line)
        return verdict._replace(notices=(*verdict.notices, notice), partial=True)
    head_note = _head_syntax_note(blob, parsed)
    if head_note is None:
        notice = SYNTAX_BLOCK_NOTICE.format(path=path, line=line)
        return verdict._replace(notices=(*verdict.notices, notice), syntax_blocked=True)
    notice = SYNTAX_OLD_NOTICE.format(path=path, line=_syntax_line(head_note))
    return verdict._replace(notices=(*verdict.notices, notice), partial=True)


# [L2] The HEAD Version's First Syntax-Error Note; None When HEAD parsed clean or has no text
def _head_syntax_note(blob: HeadBlob, parsed: ParsedFile) -> str | None:
    if blob.status != "tracked":
        return None
    head_parsed = build_parsed_file(
        blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
    )
    return next((note for note in head_parsed.parse_errors if SYNTAX_MARK in note), None)


# [L3] Line Number Out Of A `path:line: syntax error in ...` Note ("?" When Absent)
def _syntax_line(note: str) -> str:
    match = SYNTAX_LINE.search(note)
    return match.group(1) if match else "?"


# [L1] Whether The Time Budget Is Spent Now (No Deadline Means No Budget)
def _budget_spent(deadline: Deadline | None) -> bool:
    return deadline is not None and expired(deadline, monotonic())


# [L2] Budget Spent Before HEAD Comparison: Every Finding Is Context, The File Named Unchecked
def _head_skipped_verdict(gated: Sequence[Violation], notice: str) -> HookVerdict:
    return HookVerdict(
        blocking=(),
        context=tuple(gated),
        notices=(notice,),
        preexisting=0,
        skipped=(HEAD_PHASE,),
    )


# [L1] Findings In Units Whose Span Meets A Changed Hunk (A Deletion Anchors At Its Point)
def _touched(
    target: Path, parsed: ParsedFile, gated: Sequence[Violation], rename_from: str
) -> tuple[Violation, ...]:
    spans = tuple(span for block in parsed.blocks for span in unit_spans(block))
    return touched_findings(gated, spans, diff_hunks(target, rename_from))


# [L3] Findings From The Current List, In Its Order, That Belong To Any Group (Matched By Identity)
def _union_in_order(
    current: Sequence[Violation], *groups: Sequence[Violation]
) -> tuple[Violation, ...]:
    chosen = {id(entry) for group in groups for entry in group}
    return tuple(entry for entry in current if id(entry) in chosen)


# [L1] Caller Map Only When An LLM-01 Finding Is Reported; The Call-Site Scan Is Not Free
def _caller_map(reported: Sequence[Violation], parsed: ParsedFile) -> dict[str, frozenset[str]]:
    if not any(entry.rule == FRAGMENT_RULE for entry in reported):
        return {}
    return callers_by_symbol(parsed)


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
