"""Differential hook verdict: which findings of an edit are new against HEAD (spec 7.1.1, 11.1)."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path
from time import monotonic

from topdown.core.config import TopdownConfig
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.unit_symbols import UnitSpan, decision_spans
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.diff_findings import (
    HookVerdict,
    touched_findings,
    unit_fingerprints,
)
from topdown.core.report.head_compare import new_since_head
from topdown.shell.check_baseline import apply_config_baseline
from topdown.shell.git import HeadBlob, diff_hunks, head_blob
from topdown.shell.git_deadline import git_stall_text, git_stalled
from topdown.shell.grammar_probe import probe_grammar_facts

BOUNDARY_RULE = "CANON-02"
NOT_GIT_NOTICE = "Topdown hook: {name} is not in a git repository; blocking on all findings."
STALLED_NOTICE = "could not check {path} against HEAD: {cause}; findings are not proven new."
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
SYNTAX_PARTIAL_NOTICE = (
    "could not fully check {path}: parse error at line {line} (may be a grammar gap); "
    "rules ran on a partial tree"
)
SYNTAX_OLD_NOTICE = (
    "could not fully check {path}: pre-existing syntax error at line {line}; "
    "rules ran on a partial tree"
)
SYNTAX_UNKNOWN_NOTICE = (
    "could not fully check {path}: syntax error at line {line} and the HEAD version is "
    "unavailable; rules ran on a partial tree"
)
HeadState = tuple[tuple[Violation, ...], dict[str, str]]
Evaluator = Callable[[ParsedFile], Sequence[Violation]]


# [entry] Split An Edit's Findings Into Blocking, Context And Pre-Existing Using HEAD As The
# Baseline
def judge_edit(
    target: Path,
    parsed: ParsedFile,
    current: Sequence[Violation],
    config: TopdownConfig,
    *,
    blob: HeadBlob,
    evaluate: Evaluator,
    ref: str | None = "HEAD",
    deadline: Deadline | None = None,
    pregated: bool = False,
) -> HookVerdict:
    gated = tuple(current if pregated else gate_violations(current, config))
    if config.hook.block_on == "all":
        return _filtered_verdict(gated, 0, (), config)
    if blob.status == "not-git":
        kept, suppressed, baseline_notices = apply_config_baseline(gated, config)
        notices = (NOT_GIT_NOTICE.format(name=target.name),) if kept else ()
        return _verdict(kept, suppressed, (*notices, *baseline_notices))
    if blob.status == "error":
        return _head_skipped_verdict(gated, _head_error_notice(target))
    if _budget_spent(deadline):
        return _head_skipped_verdict(gated, DEGRADED_NOTICE.format(path=target, phase=HEAD_PHASE))
    raw_found, head_prints = head_state(blob, parsed, evaluate)
    head_found = tuple(raw_found if pregated else gate_violations(raw_found, config))
    touched = _touched(target, parsed, gated, rename_from=blob.rename_from, config=config, ref=ref)
    reported = new_since_head(
        gated, head_found, parsed=parsed, head_prints=head_prints, keep=touched
    )
    return _filtered_verdict(reported, len(gated) - len(reported), (), config)


# Why The HEAD Version Is Missing: A Silent Git Is Named As Such, Any Other Failure Is Generic
def _head_error_notice(target: Path) -> str:
    if git_stalled():
        return STALLED_NOTICE.format(path=target, cause=git_stall_text())
    return HEAD_ERROR_NOTICE.format(path=target)


# [entry] Fold Syntax Errors Into The Verdict: With `blocks` One Introduced By The Edit Blocks
# (check
# --changed); Without It (hook, stop) Every Parse Error Is A Partial-Check Notice, Never A Block
def with_syntax_verdict(
    verdict: HookVerdict,
    target: Path,
    parsed: ParsedFile,
    *,
    deadline: Deadline | None = None,
    ref: str | None = "HEAD",
    blocks: bool = False,
) -> HookVerdict:
    notes = [note for note in parsed.parse_errors if SYNTAX_MARK in note]
    if not notes:
        return verdict
    path, line = parsed.rel_posix_path, _syntax_line(notes[0])
    if not blocks:
        notice = SYNTAX_PARTIAL_NOTICE.format(path=path, line=line)
        return verdict._replace(notices=(*verdict.notices, notice), partial=True)
    blob = head_blob(target, ref)
    if blob.status == "error" or _budget_spent(deadline):
        notice = SYNTAX_UNKNOWN_NOTICE.format(path=path, line=line)
        return verdict._replace(notices=(*verdict.notices, notice), partial=True)
    head_note = _head_syntax_note(blob, parsed)
    if head_note is None:
        notice = SYNTAX_BLOCK_NOTICE.format(path=path, line=line)
        return verdict._replace(notices=(*verdict.notices, notice), syntax_blocked=True)
    notice = SYNTAX_OLD_NOTICE.format(path=path, line=_syntax_line(head_note))
    return verdict._replace(notices=(*verdict.notices, notice), partial=True)


# The HEAD Version's First Syntax-Error Note; None When HEAD parsed clean or has no text
def _head_syntax_note(blob: HeadBlob, parsed: ParsedFile) -> str | None:
    if blob.status != "tracked":
        return None
    head_parsed = build_parsed_file(
        blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
    )
    return next((note for note in head_parsed.parse_errors if SYNTAX_MARK in note), None)


# Line Number Out Of A `path:line: syntax error in ...` Note ("?" When Absent)
def _syntax_line(note: str) -> str:
    match = SYNTAX_LINE.search(note)
    return match.group(1) if match else "?"


# Whether The Time Budget Is Spent Now (No Deadline Means No Budget)
def _budget_spent(deadline: Deadline | None) -> bool:
    return deadline is not None and expired(deadline, monotonic())


# Budget Spent Before HEAD Comparison: Every Finding Is Context, The File Named Unchecked
def _head_skipped_verdict(gated: Sequence[Violation], notice: str) -> HookVerdict:
    return HookVerdict(
        blocking=(),
        context=tuple(gated),
        notices=(notice,),
        preexisting=0,
        skipped=(HEAD_PHASE,),
    )


# Findings In Units Whose Span Meets A Changed Hunk (A Deletion Anchors At Its Point)
def _touched(
    target: Path,
    parsed: ParsedFile,
    gated: Sequence[Violation],
    *,
    rename_from: str,
    config: TopdownConfig,
    ref: str | None,
) -> tuple[Violation, ...]:
    if config.hook.block_on != "touched":
        return ()
    if ref is None:
        return tuple(gated)
    spans: list[UnitSpan] = []
    for block in parsed.blocks:
        for decided in decision_spans(block):
            spans.extend(decided)
    return touched_findings(gated, spans, diff_hunks(target, rename_from, ref))


# Findings And Unit Fingerprints Of The HEAD Text (Ungated); Empty When HEAD Has No Text
def head_state(blob: HeadBlob, parsed: ParsedFile, evaluate: Evaluator) -> HeadState:
    if blob.status != "tracked":
        return (), {}
    head_parsed = build_parsed_file(
        blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
    )
    if not head_parsed.blocks:
        return (), {}
    return tuple(evaluate(head_parsed)), unit_fingerprints(head_parsed)


# Apply Configured Baseline Before Building The Verdict (Unchanged When baseline Is Unset)
def _filtered_verdict(
    fresh: Sequence[Violation], preexisting: int, notices: tuple[str, ...], config: TopdownConfig
) -> HookVerdict:
    kept, suppressed, baseline_notices = apply_config_baseline(fresh, config)
    return _verdict(kept, preexisting + suppressed, (*notices, *baseline_notices))


# Blocking Is Every block Finding; Context Is The warn Findings; The Rest Is Pre-Existing
def _verdict(fresh: Sequence[Violation], preexisting: int, notices: tuple[str, ...]) -> HookVerdict:
    blocking = tuple(entry for entry in fresh if entry.level == "block")
    context = tuple(entry for entry in fresh if entry.level == "warn")
    return HookVerdict(blocking, context, notices, preexisting)


# Drop CANON-02 Findings Unless Boundaries Were Declared (pure_dirs, layers, forbid, ...)
def gate_violations(violations: Sequence[Violation], config: TopdownConfig) -> list[Violation]:
    boundaries = config.boundaries
    declared = (boundaries.pure_dirs, boundaries.layers, boundaries.forbid)
    if any(declared) or boundaries.exhaustive_dirs:
        return list(violations)
    return [entry for entry in violations if entry.rule != BOUNDARY_RULE]
