"""End-of-turn check (`topdown hook --event stop`): findings new since HEAD over changed files."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import topdown
from topdown.core.balance_trade import trade_line
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.balance import BalanceTally, balance_of, merge_tallies, tally_balance
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import stop_event
from topdown.shell import runner
from topdown.shell.changed_diff import ChangedOutcome, evaluate_changed
from topdown.shell.event_log import append_event, utc_timestamp
from topdown.shell.git import head_blob, resolve_changed_paths
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_report import MAX_VIOLATION_LINES, OVERFLOW, cap_lines, per_rule_lines
from topdown.shell.runner import ScanSession, find_config_path

HEADER = "Topdown end-of-turn check:"
BASE_REF = "HEAD"
MAX_WARN_LINES = 3
EXIT_OK, EXIT_BLOCK = 0, 2


class _Judged(NamedTuple):
    """Everything one stop check found across the config groups."""

    verdict: HookVerdict
    trade: str
    files: int


# [L0] Run The Stop Check: Exit 2 (Report On Stderr) Blocks The Stop, 0 Lets The Agent Finish
def run_stop_check(raw_input: str) -> int:
    payload = _payload(raw_input)
    if payload.get("stop_hook_active") is True:
        return EXIT_OK  # Why: the stop already blocked once this turn; never loop the agent.
    try:
        return _check(payload)
    except Exception as exc:  # Why: our own bug must never block the agent from finishing.
        return _say([f"Topdown stop check crashed: {type(exc).__name__}: {exc}"])


# [L1] Scan The Governing Config Root, Judge Changed Files Against HEAD, And Report
def _check(payload: dict[str, object]) -> int:
    start = monotonic()
    raw_cwd = payload.get("cwd")
    cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd.strip() else Path.cwd()
    config_path = find_config_path(cwd)
    if config_path is None:
        return EXIT_OK
    root = config_path.parent  # Why: the agent's cwd follows its `cd`; the config governs the repo.
    sessions, error = runner.scan_grouped([str(root)])
    if not sessions:
        return _quiet(error)
    changed, change_error = resolve_changed_paths(root.resolve(), BASE_REF)
    if changed is None:
        return _quiet(change_error)
    judged = _judge(sessions, changed)
    return _emit(judged, _log(sessions[0], judged, start))


# [L2] Judge Every Group's Changed Files Against HEAD, Folding Verdicts And The Balance Trade
def _judge(sessions: Sequence[ScanSession], changed: frozenset[Path]) -> _Judged:
    outcomes: list[ChangedOutcome] = []
    before: list[BalanceTally] = []
    after: list[BalanceTally] = []
    files = 0
    for session in sessions:
        outcomes.append(evaluate_changed(session, BASE_REF, only=changed))
        touched = tuple(
            parsed for parsed in session.parsed if Path(parsed.abs_path_str).resolve() in changed
        )
        files += len(touched)
        after.append(tally_balance(touched, session.config))
        before.append(tally_balance(_head_parsed(touched), session.config))
    trade = trade_line(balance_of(merge_tallies(before)), balance_of(merge_tallies(after)))
    return _Judged(_verdict(outcomes), trade, files)


# [L3] One Verdict For All Groups: block Findings Block, warn Findings Are Context
def _verdict(outcomes: Sequence[ChangedOutcome]) -> HookVerdict:
    found: list[Violation] = []
    notices: list[str] = []
    for outcome in outcomes:
        found.extend(outcome.violations)
        notices.extend(outcome.notices)
    return HookVerdict(
        blocking=tuple(entry for entry in found if entry.level == "block"),
        context=tuple(entry for entry in found if entry.level == "warn"),
        notices=tuple(notices),
        preexisting=sum(outcome.preexisting for outcome in outcomes),
        syntax_blocked=any(outcome.syntax_blocked for outcome in outcomes),
    )


# [L3] The HEAD Version Of Each File That Has One (Untracked And Unreadable Files Have None)
def _head_parsed(touched: Sequence[ParsedFile]) -> tuple[ParsedFile, ...]:
    rows: list[ParsedFile] = []
    for parsed in touched:
        blob = head_blob(Path(parsed.abs_path_str), BASE_REF)
        if blob.status != "tracked":
            continue
        rows.append(
            build_parsed_file(
                blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
            )
        )
    return tuple(rows)


# [L2] Report: Block (2, Stderr) Only On A New block Finding Or An Introduced Syntax Error
def _emit(judged: _Judged, extra: Sequence[str]) -> int:
    verdict = judged.verdict
    warns = per_rule_lines(verdict.context)[:MAX_WARN_LINES]  # Why: the trade line is never cut.
    trade = [judged.trade] if judged.trade else []
    tail = [*warns, *trade, *verdict.notices, *extra]
    if _is_blocked(verdict):
        listed = cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW)
        print("\n".join([HEADER, *listed, *tail]), file=sys.stderr)
        return EXIT_BLOCK
    return _say(tail)


# [L2] Append The `stop` Event When The Config Logs; A Failed Write Is One Notice Line
def _log(session: ScanSession, judged: _Judged, start: float) -> list[str]:
    if not session.config.hook.log:
        return []
    verdict = judged.verdict
    outcome = "blocked" if _is_blocked(verdict) else "warned" if verdict.context else "clean"
    event = stop_event(
        ts=utc_timestamp(),
        outcome=outcome,
        verdict=verdict,
        files=judged.files,
        ms=int((monotonic() - start) * 1000),
        version=topdown.__version__,
    )
    reason = append_event(session.config_root, event)
    if reason is None:
        return []
    return [f"Topdown stop check: event log not written ({reason})."]


# [L3] Whether The Verdict Stops The Agent From Finishing
def _is_blocked(verdict: HookVerdict) -> bool:
    return bool(verdict.blocking) or verdict.syntax_blocked


# [L3] Stop Payload As An Object ({} When Empty Or Not JSON)
def _payload(raw_input: str) -> dict[str, object]:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


# [L2] A Check That Could Not Run Never Blocks The Agent From Finishing; Say Why Once
def _quiet(reason: str | None) -> int:
    return _say([f"Topdown stop check skipped: {(reason or 'scan failed').rstrip('.')}."])


# [L3] Non-Blocking Info For The User: Stop-Hook stdout JSON `systemMessage` (Exit 0)
def _say(lines: Sequence[str]) -> int:
    if lines:
        print(json.dumps({"systemMessage": "\n".join(lines)}))
    return EXIT_OK
