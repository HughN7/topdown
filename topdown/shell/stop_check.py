"""End-of-turn check (`topdown hook --event stop`): findings new since HEAD over changed files."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, NamedTuple

import topdown
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_tighten import stricter_hook
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import edit_outcome, stop_event
from topdown.core.report.stop_identity import (
    findings_hash,
    ignored_hash,
    ignored_unchanged,
    repeated_block,
    same_findings_lines,
)
from topdown.core.report.warn_select import warn_lines
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.base_config import base_config_for
from topdown.shell.check_baseline import baseline_error_notice
from topdown.shell.config_walk import config_errors
from topdown.shell.event_log import append_event, read_events, utc_timestamp
from topdown.shell.git import (
    BaseRef,
    changed_since_base,
    git_root_of,
    memoized_git_roots,
)
from topdown.shell.git_deadline import git_stall_text, git_stalled, hook_git_deadline
from topdown.shell.git_ignored import ignored_listing
from topdown.shell.hook_report import MAX_VIOLATION_LINES, OVERFLOW, cap_lines, per_rule_lines
from topdown.shell.hook_session import session_id
from topdown.shell.ignored_notice import ApprovedExcluder, ignored_line
from topdown.shell.runner import find_config_path
from topdown.shell.setup_health import setup_health
from topdown.shell.stop_crash import (
    INTERNAL_FAILURE,
    INTERNAL_FAILURE_ACTIVE,
    crash_error,
    record_crash,
)
from topdown.shell.stop_reach import Reach, reached
from topdown.shell.stop_report import (
    StopState,
    bypass_lines,
    current_state,
    deduped_warn_lines,
    pending_lines,
    read_state,
    write_state,
)
from topdown.shell.workspace_config import read_config_file

if TYPE_CHECKING:
    from topdown.shell.stop_outcome import StopJudgement

HEADER = "Topdown end-of-turn check:"
UNHEALTHY = "Topdown setup is unhealthy:"
DOCTOR_LINE = "A human must run `topdown doctor` and restore topdown.toml."
CONFIG_BLOCK = (
    "Topdown end-of-turn check: {error} The project config must parse before the turn can end."
)
MAX_GUARD_LINES = 5
IGNORED_LIMIT = 1000
MAX_SHORT_LINES = 100  # Why: past this the capped full text is shorter than a location list
LOG_OFF_LINE = (
    "Topdown stop check: cannot recheck edits blocked this session, because the hook log is off"
    " ([hook] log = false in the approved config)."
)
LOOP_GUARD = (
    "Topdown: {count} block finding(s) remain after the agent was asked to fix them;"
    " the turn ended anyway."
)
LOOP_GUARD_ERROR = (
    "Topdown: the stop check could not run after the agent was asked to fix findings"
    " ({error}); the turn ended anyway."
)
STOP_GAP = "Topdown stop check: could not check {names} in {checkout}: {why}."
STOP_LOG_NOT_WRITTEN = "Topdown stop check: event log not written ({reason})."
STOP_UNJUDGED = HEADER + " could not judge the changed files: {cause}."
STOP_SKIPPED = "Topdown stop check skipped: {text}."
EXIT_OK, EXIT_BLOCK = 0, 2
_EMPTY = HookVerdict((), (), ())


class _Judged(NamedTuple):
    """Everything one stop check found across the config groups."""

    verdict: HookVerdict
    trade: str
    files: int
    pending: tuple[tuple[str, int, str], ...] = ()
    unchecked: tuple[str, ...] = ()
    duplicates_unfinished: bool = False


class _Memory(NamedTuple):
    """The session id and the event log read once before this stop writes its own event."""

    session: str
    events: tuple[dict[str, object], ...] | None


class _Ignored(NamedTuple):
    """The git-ignored sources line, the set's hash to log, and whether it may print alone."""

    line: str = ""
    digest: str = ""
    alone: bool = False


class _Report(NamedTuple):
    """The human-facing bypass lines of one stop and the state to remember."""

    root: Path
    state: StopState
    lines: tuple[str, ...]
    problems: tuple[str, ...] = ()
    previous: StopState | None = None
    save_state: bool = True


# [entry] Run The Stop Check: Exit 2 (Report On Stderr) Blocks The Stop, 0 Lets The Agent Finish
def run_stop_check(raw_input: str) -> int:
    payload = _payload(raw_input)
    # Why: a stop that already blocked once this turn never loops the agent; it only reports.
    report_only = payload.get("stop_hook_active") is True
    try:
        with hook_git_deadline(), memoized_git_roots():
            return _check(payload, report_only=report_only)
    except Exception as exc:  # Why: our own bug is told loudly, never passed as a clean stop.
        return _crashed(exc, payload, report_only=report_only)


# An Internal Crash Fails Closed Once (Exit 2); After A Block Was Ignored It Ends The Session
def _crashed(exc: Exception, payload: dict[str, object], *, report_only: bool) -> int:
    error = crash_error(exc)
    record_crash(_payload_cwd(payload), error)
    if report_only:  # Why: Claude Code retries a blocked stop; a second block would loop.
        return _say([INTERNAL_FAILURE_ACTIVE.format(error=error)])
    print(INTERNAL_FAILURE.format(error=error), file=sys.stderr)
    return EXIT_BLOCK


# Judge Changed Files Against The Base Under The Stricter Config, And Report
def _check(payload: dict[str, object], *, report_only: bool) -> int:
    start = monotonic()
    cwd = _payload_cwd(payload)
    config_path = find_config_path(cwd)
    git_top = git_root_of(cwd)
    if git_top is None:
        return _not_judged("not a git repository", report_only, say_report_only=False)
    root = git_top.resolve()  # Why: judge from the git root, like the edit hook
    log_root = config_path.parent if config_path is not None else root
    health = setup_health(root)
    base = health.base
    config = _log_config(log_root, config_path, base)  # a bad one is reported below
    changed, change_error = changed_since_base(root, base, resolved=False)
    if changed is None:
        return _not_judged(change_error, report_only, say_report_only=report_only)
    report = _report_for(root, base, health.problems, save_state=config.hook.log)
    reach = reached(root, log_root, session_id(payload))
    sources = _changed_sources(changed, reach)
    memory = _memory(config, log_root, session_id(payload))
    ignored = _ignored_notice(root, memory, base)
    if not sources and not reach.elsewhere:
        notes = _log(config, log_root, _EMPTY, files=0, start=start, memory=memory, ignored=ignored)
        extra = (*_log_off_lines(config), *notes, *baseline_error_notice(config), *reach.lines)
        return _emit(
            _Judged(_EMPTY, "", 0),
            extra,
            tuple(config_errors(root)),
            report,
            report_only=report_only,
            ignored=ignored,
        )
    judgement, reason = _judge_all(root, base, sources, reach, start=start, report_only=report_only)
    if judgement is None:
        return _not_judged(reason, report_only, say_report_only=report_only)
    judged = _judged_from(judgement)
    repeated = _repeats_last_block(memory, judged.verdict)  # before `_log` writes
    notes = _log(
        config,
        log_root,
        judged.verdict,
        files=judged.files,
        start=start,
        memory=memory,
        ignored=ignored,
        report_only=report_only,
    )
    extra = (*_log_off_lines(config), *notes, *judgement.notices, *reach.lines)
    return _emit(
        judged,
        extra,
        judgement.config_errors,
        report,
        report_only=report_only,
        repeated=repeated,
        ignored=ignored,
    )


# Source Files Changed Since Base Plus Blocked Files Reached In This Repo
def _changed_sources(changed: Iterable[Path], reach: Reach) -> frozenset[Path]:
    return (
        frozenset(
            path
            for path in changed
            if spec_for_path(str(path)) is not None or is_svelte_path(str(path))
        )
        | reach.here
    )


# The Stop Judgement As The Fields The Report Reads
def _judged_from(judgement: StopJudgement) -> _Judged:
    return _Judged(
        judgement.verdict,
        judgement.trade,
        judgement.files,
        judgement.pending,
        judgement.unchecked,
        judgement.duplicates_unfinished,
    )


# Judge This Repo's Files, Then The Blocked Files Of Sibling Checkouts Against Their Own Base
def _judge_all(
    root: Path,
    base: BaseRef,
    sources: frozenset[Path],
    reach: Reach,
    *,
    start: float,
    report_only: bool,
) -> tuple[StopJudgement | None, str | None]:
    from topdown.shell import stop_judge  # Why: the clean-tree fast path never loads the judge.
    from topdown.shell.stop_outcome import StopJudgement, merge_judgements

    judgement = StopJudgement(_EMPTY, (), "", 0)
    if sources:
        with stop_judge.batched_base_blobs(root, base, sources):
            found, reason = stop_judge.judge_changed(
                root, base, sources, start=start, report_only=report_only
            )
        if found is None:
            return None, reason
        judgement = found
    gaps: list[str] = []
    for checkout, files in reach.elsewhere:
        other_base = setup_health(checkout).base
        with stop_judge.batched_base_blobs(checkout, other_base, files):
            other, why = stop_judge.judge_changed(
                checkout, other_base, files, start=start, report_only=report_only
            )
        if other is None:  # Why: named, never silent; the primary result still stands.
            names = ", ".join(sorted(path.name for path in files))
            gaps.append(STOP_GAP.format(names=names, checkout=checkout, why=why))
            continue
        judgement = merge_judgements(judgement, other)
    return judgement._replace(notices=(*judgement.notices, *gaps)), None


# The Bypass Lines Of This Stop (Base Notice Once Per Change, Moves, Env)
def _report_for(
    root: Path, base: BaseRef, problems: tuple[str, ...] = (), *, save_state: bool = True
) -> _Report:
    state = current_state(base)
    previous = read_state(root)
    if problems:  # Why: the unhealthy-setup block already says what to do; no second story.
        return _Report(root, state, (), problems, previous, save_state)
    base_changed = previous is None or previous.base != state.base
    lines = [base.notice] if base.notice and base_changed else []
    lines.extend(bypass_lines(previous, state, os.environ))
    return _Report(root, state, tuple(lines), problems, previous, save_state)


# Report: Block (2, Stderr) Only On A block Finding, A Broken Config Or An Unfinished Check
def _emit(
    judged: _Judged,
    extra: Sequence[str],
    config_errors: Sequence[str],
    report: _Report,
    *,
    report_only: bool,
    repeated: bool = False,
    ignored: _Ignored = _Ignored(),
) -> int:
    verdict = judged.verdict
    warns = warn_lines(verdict.context)  # Why: the trade line is never cut.
    trade = [judged.trade] if judged.trade else []
    pending = pending_lines(judged.pending)
    unhealthy = [UNHEALTHY, *(f"  {line}" for line in report.problems)] if report.problems else []
    tail = list(dict.fromkeys([*warns, *trade, *verdict.notices, *extra, *report.lines, *pending]))
    unfinished = bool(judged.unchecked) or judged.duplicates_unfinished
    incomplete = unfinished and not report_only  # Why: never a silent pass
    loud = bool(verdict.blocking or config_errors or incomplete or report.problems)
    tail = _with_ignored(tail, ignored, loud=loud)
    if report.problems and not report_only:
        listed = cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW)
        broken = [CONFIG_BLOCK.format(error=error.rstrip()) for error in config_errors]
        print("\n".join([*unhealthy, *broken, *listed, DOCTOR_LINE, *tail]), file=sys.stderr)
        return EXIT_BLOCK
    tail = [*unhealthy, *([DOCTOR_LINE] if unhealthy else []), *tail]
    # Why: a parse error never blocks Stop (guides/hooks.md); "could not fully check" is the notice.
    if verdict.blocking or config_errors or incomplete:
        if report_only:
            _save_state(report, warn_hash="")  # Why: a blocked stop reports its moves again.
            return _say(_guard_lines(judged, config_errors, tail))
        _save_state(report)
        broken = [CONFIG_BLOCK.format(error=error.rstrip()) for error in config_errors]
        listed = _listed_blocks(verdict, repeated=repeated, held_back=bool(broken or incomplete))
        print("\n".join([*(broken or [HEADER]), *listed, *tail]), file=sys.stderr)
        return EXIT_BLOCK
    shown_warns, warn_hash = deduped_warn_lines(warns, len(verdict.context), report.previous)
    quiet_tail = list(
        dict.fromkeys([*shown_warns, *trade, *verdict.notices, *extra, *report.lines, *pending])
    )
    quiet_tail = [*unhealthy, *([DOCTOR_LINE] if unhealthy else []), *quiet_tail]
    _save_state(report, warn_hash=warn_hash)
    return _say(_with_ignored(quiet_tail, ignored, loud=loud))


# Persist Stop State Only When Hook Logging Is Enabled (Preserving warn_hash When None)
def _save_state(report: _Report, *, warn_hash: str | None = None) -> None:
    if not report.save_state:
        return
    if warn_hash is None:
        warn_hash = report.previous.warn_hash if report.previous is not None else ""
    write_state(report.root, report.state._replace(warn_hash=warn_hash))


# The Tail With The Git-Ignored Line Added: Alone When The Session Remembers The Set, Else Only
# Beside Output Stop Already Has (A Note: Never A Finding, Never The Exit Code)
def _with_ignored(tail: list[str], ignored: _Ignored, *, loud: bool) -> list[str]:
    if ignored.line and (ignored.alone or loud or tail):
        return [*tail, ignored.line]
    return tail


# The Block Lines: Every Location Without Hint Text For A Repeated Block, Else The Full Text
def _listed_blocks(verdict: HookVerdict, *, repeated: bool, held_back: bool) -> list[str]:
    if repeated and not held_back and 0 < len(verdict.blocking) <= MAX_SHORT_LINES:
        return same_findings_lines(verdict.blocking)
    return cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW)


# The Loop-Guard Message: How Many Block Findings Remain, A Few Of Them, And The Tail
def _guard_lines(judged: _Judged, config_errors: Sequence[str], tail: Sequence[str]) -> list[str]:
    verdict = judged.verdict
    count = len(verdict.blocking) + len(config_errors)
    shown = [error.rstrip() for error in config_errors][:MAX_GUARD_LINES]
    shown += per_rule_lines(verdict.blocking)[: MAX_GUARD_LINES - len(shown)]
    return [LOOP_GUARD.format(count=count), *shown, *tail]


# The Config The Event Log Follows: The Nearest topdown.toml (Else Built-In Defaults), Its
# [hook] Tightened Against The Approved (Base) One: An Unapproved log = false Cannot Switch It Off
def _log_config(root: Path, config_path: Path | None, base: BaseRef) -> TopdownConfig:
    if config_path is None:
        disk = load_config_from_toml(None, root.as_posix())[0]
    else:
        disk = read_config_file(config_path)[0]
    approved = base_config_for(root, base, disk).config
    return replace(disk, hook=stricter_hook(approved.hook, disk.hook))


# The One Named Line When The Approved Config Turns The Hook Log Off (Else No Line)
def _log_off_lines(config: TopdownConfig) -> tuple[str, ...]:
    return () if config.hook.log else (LOG_OFF_LINE,)


# What The Event Log Remembers For This Session; No Memory (None) When It Is Off Or Unreadable
def _memory(config: TopdownConfig, log_root: Path, session: str) -> _Memory:
    if not config.hook.log or not session:
        return _Memory(session, None)
    try:
        events, _skipped = read_events(log_root)
    except (OSError, ValueError, RecursionError, MemoryError):
        return _Memory(session, None)
    return _Memory(session, events)


# Whether This Session's Last Stop Blocked With These Same Findings (Any Doubt: False)
def _repeats_last_block(memory: _Memory, verdict: HookVerdict) -> bool:
    if memory.events is None or not verdict.blocking:
        return False
    return repeated_block(memory.events, memory.session, findings_hash(verdict.blocking))


# The Non-Blocking Line For Git-Ignored Source Files: Said Once Per Change Of The Set Within A
# Session; Without Memory It Is Offered Every Time (Printed Only Beside Output Stop Already Has)
def _ignored_notice(root: Path, memory: _Memory, base: BaseRef) -> _Ignored:
    listing = ignored_listing(root, IGNORED_LIMIT, ApprovedExcluder(root, base))
    if not listing.paths:
        return _Ignored()
    digest = ignored_hash(listing.paths, complete=listing.complete)
    if memory.events is not None and ignored_unchanged(memory.events, memory.session, digest):
        return _Ignored(digest=digest)
    return _Ignored(ignored_line(listing), digest, alone=memory.events is not None)


# Append The `stop` Event When The Config Logs; A Failed Write Is One Notice Line
def _log(
    config: TopdownConfig,
    root: Path,
    verdict: HookVerdict,
    *,
    files: int,
    start: float,
    memory: _Memory,
    ignored: _Ignored,
    report_only: bool = False,
) -> list[str]:
    if not config.hook.log:
        return []
    blocked_hash = "" if report_only or not verdict.blocking else findings_hash(verdict.blocking)
    event = stop_event(
        ts=utc_timestamp(),
        outcome=edit_outcome(verdict),
        verdict=verdict,
        files=files,
        ms=int((monotonic() - start) * 1000),
        version=topdown.__version__,
        session=memory.session,
        findings_hash=blocked_hash,
        ignored_hash=ignored.digest,
    )
    reason = append_event(root, event)
    if reason is None:
        return []
    return [STOP_LOG_NOT_WRITTEN.format(reason=reason)]


# The Working Directory The Payload Names (The Process Directory When It Names none)
def _payload_cwd(payload: dict[str, object]) -> Path:
    raw_cwd = payload.get("cwd")
    return Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd.strip() else Path.cwd()


# Stop Payload As An Object ({} When Empty Or Not JSON)
def _payload(raw_input: str) -> dict[str, object]:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


# The Changed Files Were Not Judged: Block When Git Went Silent, Otherwise Skip With A Reason
def _not_judged(reason: str | None, report_only: bool, *, say_report_only: bool) -> int:
    if not git_stalled():
        return _say(skip_lines(reason, report_only=say_report_only))
    cause = git_stall_text()
    if report_only:  # Why: the loop guard, as for every other unfinished check
        return _say(skip_lines(cause, report_only=True))
    print(STOP_UNJUDGED.format(cause=cause), file=sys.stderr)
    return EXIT_BLOCK


# Why A Check Could Not Run (Loud After A First Block That Was Ignored); It Never Blocks
def skip_lines(reason: str | None, *, report_only: bool) -> list[str]:
    text = (reason or "scan failed").rstrip(".")
    if report_only:
        return [LOOP_GUARD_ERROR.format(error=text)]
    return [STOP_SKIPPED.format(text=text)]


# Non-Blocking Info For The User: Stop-Hook stdout JSON `systemMessage` (Exit 0)
def _say(lines: Sequence[str]) -> int:
    if lines:
        print(json.dumps({"systemMessage": "\n".join(lines)}))
    return EXIT_OK
