"""Hook violation analysis and capped report rendering (shell: reads the edited file)."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import topdown
from topdown.core.config import TopdownConfig
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation, format_rule_label
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import edit_event, edit_outcome
from topdown.core.report.order_group import group_by_caller
from topdown.core.report.warn_select import warn_lines
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule
from topdown.shell.config_origin import stricter_than_disk_notes
from topdown.shell.event_log import LOG_DIR, append_event, prepare_log_dir, utc_timestamp
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_basis import HookBasis, judged_config
from topdown.shell.hook_diff import SYNTAX_MARK
from topdown.shell.hook_judge import judge_target
from topdown.shell.hook_session import current_session

MAX_VIOLATION_LINES = 15
MAX_OUTLINE_LINES = 20
MAX_PER_RULE = 3
OVERFLOW = "... (+more violations omitted; run checker directly for full output)"
JOINER = chr(10)
CR_LF = chr(13) + chr(10)
OUTLINE_RULES = frozenset({"LLM-08"})
OUTLINE_RULE_CATEGORIES = frozenset({("CANON-01", "order"), ("CANON-01", "call-depth")})
OUTLINE_PHASE = "outline"
PARTIAL_NOTICE = "Topdown hook: partial, budget {budget} ms exceeded; skipped: {phases}."
PARSE_NOTE = "Topdown hook: {note}"
LOG_NOT_WRITTEN = "Topdown hook: event log not written ({reason})."
UNCHECKED_CONTEXT = "could not check {target}: {reason}"
UNCHECKED_STDERR = "Topdown " + UNCHECKED_CONTEXT
VIOLATIONS_HEADER = "Topdown violations in {target}:"
OUTLINE_HEADER = "Module outline:"
OUTLINE_TRUNCATED = "... (truncated)"
PREEXISTING_NOTE = (
    '{count} pre-existing findings in this file not shown; run "topdown check {target}".'
)
PREEXISTING_STATE_FILE = "preexisting-note-state.json"
RULE_OVERFLOW = "{label} +{extra} more of the same"


class HookOutcome(NamedTuple):
    code: int
    context: str


UNCHECKED_VERDICT = HookVerdict((), (), ())


# [entry] Parse Once, Judge Against The Base, Print A Capped Report Only When A New block Remains
def analyze_and_report(
    target: Path,
    basis: HookBasis,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None,
    file_rules: Sequence[FileRule] | None,
) -> HookOutcome:
    config = judged_config(basis)
    rel_posix = basis.rel_current
    deadline = Deadline(monotonic(), config.hook.budget_ms / 1000)
    try:
        source = target.read_text(encoding="utf-8")
        parsed = build_parsed_file(source, rel_posix, str(target), probe_grammar_facts())
        if _is_unparsed(parsed):
            unchecked = unchecked_outcome(target, parsed.parse_errors[0])
            return _log_outcome(config, rel_posix, None, deadline=deadline, outcome=unchecked)
        _print_other_notes(parsed)
        verdict = judge_target(
            target,
            parsed,
            basis,
            block_rules=block_rules,
            file_rules=file_rules,
            deadline=deadline,
        ).verdict
        outline_text, outline_skipped = _outline_for(parsed, verdict, deadline)
    except Exception as exc:
        unchecked = unchecked_outcome(target, str(exc))
        return _log_outcome(config, rel_posix, None, deadline=deadline, outcome=unchecked)
    verdict = verdict._replace(
        skipped=(*verdict.skipped, *outline_skipped),
        notices=(*verdict.notices, *provenance_notes(basis)),  # a note: context on 0, stderr on 2
    )
    if verdict.skipped:
        print(partial_notice(config.hook.budget_ms, verdict.skipped), file=sys.stderr)
    show_preexisting = (
        _should_show_preexisting(
            Path(config.root_posix), current_session(), rel_posix, verdict.preexisting
        )
        if config.hook.log
        else verdict.preexisting > 0
    )
    if not (verdict.blocking or verdict.syntax_blocked):
        context = HookOutcome(0, context_text(verdict, target, show_preexisting=show_preexisting))
        return _log_outcome(config, rel_posix, verdict, deadline=deadline, outcome=context)
    print(
        blocking_report(verdict, target, outline_text, show_preexisting=show_preexisting),
        file=sys.stderr,
    )
    return _log_outcome(config, rel_posix, verdict, deadline=deadline, outcome=HookOutcome(2, ""))


# True When The Pre-Existing Count Changed For This Session And File (Clears On 0)
def _should_show_preexisting(config_root: Path, session: str, rel_posix: str, count: int) -> bool:
    state = _read_preexisting_state(config_root)
    session_counts = state.get(session, {})
    if count <= 0:
        _clear_preexisting_entry(config_root, state, session, rel_posix)
        return False
    if session_counts.get(rel_posix) == count:
        return False
    session_counts[rel_posix] = count
    state[session] = session_counts
    _write_preexisting_state(config_root, state)
    return True


# Remove One File's Recorded Pre-Existing Count (And Empty Session Bucket) If Present
def _clear_preexisting_entry(
    config_root: Path, state: dict[str, dict[str, int]], session: str, rel_posix: str
) -> None:
    session_counts = state.get(session)
    if not session_counts or rel_posix not in session_counts:
        return
    del session_counts[rel_posix]
    if not session_counts:
        state.pop(session, None)
    _write_preexisting_state(config_root, state)


# Load Per-Session, Per-File Pre-Existing Counts; Corrupt Or Missing State Reads As Empty
def _read_preexisting_state(config_root: Path) -> dict[str, dict[str, int]]:
    state_path = config_root / LOG_DIR / PREEXISTING_STATE_FILE
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    loaded: dict[str, dict[str, int]] = {}
    for session_key, entries in raw.items():
        if not isinstance(session_key, str) or not isinstance(entries, dict):
            continue
        cleaned = {
            path_key: value
            for path_key, value in entries.items()
            if isinstance(path_key, str) and isinstance(value, int) and not isinstance(value, bool)
        }
        if cleaned:
            loaded[session_key] = cleaned
    return loaded


# Persist Pre-Existing Counts Under `.topdown/`; Missing Or Read-Only Dir Never Crashes
def _write_preexisting_state(config_root: Path, state: dict[str, dict[str, int]]) -> None:
    try:
        prepare_log_dir(config_root / LOG_DIR)
        state_path = config_root / LOG_DIR / PREEXISTING_STATE_FILE
        state_path.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        return


# Stderr Lines For Parse Notes That Are Not Syntax Errors (Those Travel In The Verdict)
def _print_other_notes(parsed: ParsedFile) -> None:
    for note in parsed.parse_errors:
        if SYNTAX_MARK not in note:
            print(PARSE_NOTE.format(note=note), file=sys.stderr)


# Where A Stricter Approved Config Came From, As Verdict Notes (Empty When It Matches The Disk)
def provenance_notes(basis: HookBasis) -> tuple[str, ...]:
    return stricter_than_disk_notes(basis, Path(basis.current.root_posix))


# A Parse Failure With Nothing To Judge That Is Not A Syntax Error (Grammar Missing And Alike)
def _is_unparsed(parsed: ParsedFile) -> bool:
    if parsed.blocks or not parsed.parse_errors:
        return False
    return not all(SYNTAX_MARK in note for note in parsed.parse_errors)


# Record One Edit In The Local Event Log When Configured; Pass The Hook Outcome Through
def _log_outcome(
    config: TopdownConfig,
    rel_posix: str,
    verdict: HookVerdict | None,
    *,
    deadline: Deadline,
    outcome: HookOutcome,
) -> HookOutcome:
    if not config.hook.log:
        return outcome
    reported = verdict if verdict is not None else UNCHECKED_VERDICT
    event = edit_event(
        ts=utc_timestamp(),
        rel_path=rel_posix,
        outcome=edit_outcome(verdict),
        verdict=reported,
        legacy=reported.preexisting,
        ms=int((monotonic() - deadline.start) * 1000),
        version=topdown.__version__,
        block_on=config.hook.block_on,
        session=current_session(),
    )
    reason = append_event(Path(config.root_posix), event)
    if reason is not None:
        # The notice is the only effect of a failed log write: the exit code is the outcome's.
        print(LOG_NOT_WRITTEN.format(reason=reason), file=sys.stderr)
    return outcome


# Module Outline For A Blocking Verdict; Over Budget It Is Skipped And Named As Skipped
def _outline_for(
    parsed: ParsedFile, verdict: HookVerdict, deadline: Deadline
) -> tuple[str, tuple[str, ...]]:
    wants_outline = any(
        entry.rule in OUTLINE_RULES or (entry.rule, entry.category) in OUTLINE_RULE_CATEGORIES
        for entry in verdict.blocking
    )
    if not wants_outline:
        return "", ()
    if expired(deadline, monotonic()):
        return "", (OUTLINE_PHASE,)
    return render_outline_block(parsed), ()


# Stderr Line Naming The Phases The Time Budget Cut Short
def partial_notice(budget_ms: int, skipped: Sequence[str]) -> str:
    return PARTIAL_NOTICE.format(budget=budget_ms, phases=", ".join(skipped))


# A File That Could Not Be Checked Is Loud: stderr Line Plus Agent Context (Edit Allowed)
def unchecked_outcome(target: Path, reason: str) -> HookOutcome:
    print(UNCHECKED_STDERR.format(target=target, reason=reason), file=sys.stderr)
    return HookOutcome(0, UNCHECKED_CONTEXT.format(target=target, reason=reason))


# Stderr Report For A Blocking Edit: Topline, New Findings, Warns, Pre-Existing Count, Outline
def blocking_report(
    verdict: HookVerdict, target: Path, outline_text: str, *, show_preexisting: bool = True
) -> str:
    lines = [VIOLATIONS_HEADER.format(target=target)]
    lines.extend(cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW))
    lines.extend(tail_lines(verdict, target, show_preexisting=show_preexisting))
    if outline_text:
        outline_lines = outline_text.rstrip(CR_LF).splitlines()
        lines.append(OUTLINE_HEADER)
        lines.extend(cap_lines(outline_lines, MAX_OUTLINE_LINES, OUTLINE_TRUNCATED))
    return JOINER.join(lines)


# Non-Blocking Text For The Agent: Context Lines First, Then Pre-Existing Count And Notices
def context_text(verdict: HookVerdict, target: Path, *, show_preexisting: bool = True) -> str:
    return JOINER.join(tail_lines(verdict, target, show_preexisting=show_preexisting))


# One Context Line Per Distinct Warn Rule (Then A Count Line), The Pre-Existing Count, Notices
def tail_lines(verdict: HookVerdict, target: Path, *, show_preexisting: bool = True) -> list[str]:
    lines = warn_lines(verdict.context)
    if show_preexisting and verdict.preexisting:
        lines.append(PREEXISTING_NOTE.format(count=verdict.preexisting, target=target))
    return [*lines, *verdict.notices]


# `<level> path:line: [RULE/cat] message` Lines, Level Per Finding, Capped Per Rule Key
# The cap counts raw findings; the shown ones are then grouped by caller (text only).
def per_rule_lines(findings: Sequence[Violation]) -> list[str]:
    kept: list[Violation] = []
    shown: dict[str, int] = {}
    for entry in findings:
        label = format_rule_label(entry.rule, entry.category)
        shown[label] = shown.get(label, 0) + 1
        if shown[label] <= MAX_PER_RULE:
            kept.append(entry)
    lines = group_by_caller(kept)
    for label, count in shown.items():
        if count > MAX_PER_RULE:
            lines.append(RULE_OVERFLOW.format(label=label, extra=count - MAX_PER_RULE))
    return lines


# Render The Module Outline Lazily (Lane C owns core/report/outline; avoids a cli cycle)
def render_outline_block(parsed: ParsedFile) -> str:
    try:
        from topdown.core.report.outline import render_outline_text
    except ImportError:
        return ""
    return render_outline_text(parsed)


# Cap Output Lines
def cap_lines(lines: list[str], max_lines: int, overflow_line: str) -> list[str]:
    if len(lines) <= max_lines:
        return lines
    return [*lines[:max_lines], overflow_line]
