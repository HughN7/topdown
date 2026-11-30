"""End-of-turn check (`topdown hook --event stop`): findings new since HEAD over changed files."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import topdown
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import edit_outcome, stop_event
from topdown.core.report.warn_select import warn_lines
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.config_walk import config_errors
from topdown.shell.event_log import append_event, utc_timestamp
from topdown.shell.git import changed_since_base, git_root_of, memoized_git_roots
from topdown.shell.hook_basis import base_ref_for
from topdown.shell.hook_report import MAX_VIOLATION_LINES, OVERFLOW, cap_lines, per_rule_lines
from topdown.shell.runner import find_config_path
from topdown.shell.workspace_config import read_config_file

HEADER = "Topdown end-of-turn check:"
CONFIG_BLOCK = (
    "Topdown end-of-turn check: {error} The project config must parse before the turn can end."
)
MAX_GUARD_LINES = 5
LOOP_GUARD = (
    "Topdown: {count} block finding(s) remain after the agent was asked to fix them;"
    " the turn ended anyway."
)
EXIT_OK, EXIT_BLOCK = 0, 2
_EMPTY = HookVerdict((), (), ())


class _Judged(NamedTuple):
    """Everything one stop check found across the config groups."""

    verdict: HookVerdict
    trade: str
    files: int


# [L0] Run The Stop Check: Exit 2 (Report On Stderr) Blocks The Stop, 0 Lets The Agent Finish
def run_stop_check(raw_input: str) -> int:
    payload = _payload(raw_input)
    # Why: a stop that already blocked once this turn never loops the agent; it only reports.
    report_only = payload.get("stop_hook_active") is True
    try:
        with memoized_git_roots():
            return _check(payload, report_only=report_only)
    except Exception as exc:  # Why: our own bug must never block the agent from finishing.
        return _say([f"Topdown stop check crashed: {type(exc).__name__}: {exc}"])


# [L1] Judge Changed Files Against The Base Under The Stricter Config, And Report
def _check(payload: dict[str, object], *, report_only: bool) -> int:
    start = monotonic()
    raw_cwd = payload.get("cwd")
    cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd.strip() else Path.cwd()
    config_path = find_config_path(cwd)
    git_top = git_root_of(cwd)
    if git_top is None:
        return _quiet("not a git repository") if config_path is not None else EXIT_OK
    root = (
        git_top.resolve()
    )  # Why: judge from the git root, like the edit hook (every governed file).
    log_root = config_path.parent if config_path is not None else root
    config = _log_config(log_root, config_path)  # a bad one is reported below
    base = base_ref_for(root)
    changed, change_error = changed_since_base(root, base, resolved=False)
    if changed is None:
        return _quiet(change_error)
    sources = frozenset(
        path
        for path in changed
        if spec_for_path(str(path)) is not None or is_svelte_path(str(path))
    )
    if not sources:
        notes = _log(config, log_root, _EMPTY, files=0, start=start)
        return _emit(_Judged(_EMPTY, "", 0), notes, tuple(config_errors(root)), report_only)
    from topdown.shell import stop_judge  # Why: the clean-tree fast path never loads the judge.

    with stop_judge.batched_base_blobs(root, base, sources):
        judgement, reason = stop_judge.judge_changed(root, base, sources, start=start)
    if judgement is None:
        return _quiet(reason)
    judged = _Judged(judgement.verdict, judgement.trade, judgement.files)
    notes = _log(config, log_root, judged.verdict, files=judged.files, start=start)
    return _emit(judged, (*notes, *judgement.notices), judgement.config_errors, report_only)


# [L2] Report: Block (2, Stderr) Only On A New block Finding Or An Introduced Syntax Error
def _emit(
    judged: _Judged,
    extra: Sequence[str],
    config_errors: Sequence[str] = (),
    report_only: bool = False,
) -> int:
    verdict = judged.verdict
    warns = warn_lines(verdict.context)  # Why: the trade line is never cut.
    trade = [judged.trade] if judged.trade else []
    tail = [*warns, *trade, *verdict.notices, *extra]
    if verdict.blocking or verdict.syntax_blocked or config_errors:
        if report_only:
            return _say(_guard_lines(judged, config_errors, tail))
        listed = cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW)
        broken = [CONFIG_BLOCK.format(error=error.rstrip()) for error in config_errors]
        print("\n".join([*(broken or [HEADER]), *listed, *tail]), file=sys.stderr)
        return EXIT_BLOCK
    return _say(tail)


# [L3] The Loop-Guard Message: How Many Block Findings Remain, A Few Of Them, And The Tail
def _guard_lines(judged: _Judged, config_errors: Sequence[str], tail: Sequence[str]) -> list[str]:
    verdict = judged.verdict
    count = len(verdict.blocking) + len(config_errors) + (1 if verdict.syntax_blocked else 0)
    shown = [error.rstrip() for error in config_errors][:MAX_GUARD_LINES]
    shown += per_rule_lines(verdict.blocking)[: MAX_GUARD_LINES - len(shown)]
    return [LOOP_GUARD.format(count=count), *shown, *tail]


# [L3] The Config The Event Log Follows: The Nearest topdown.toml, Else Built-In Defaults
def _log_config(root: Path, config_path: Path | None) -> TopdownConfig:
    if config_path is None:
        return load_config_from_toml(None, root.as_posix())[0]
    return read_config_file(config_path)[0]


# [L2] Append The `stop` Event When The Config Logs; A Failed Write Is One Notice Line
def _log(
    config: TopdownConfig, root: Path, verdict: HookVerdict, *, files: int, start: float
) -> list[str]:
    if not config.hook.log:
        return []
    event = stop_event(
        ts=utc_timestamp(),
        outcome=edit_outcome(verdict),
        verdict=verdict,
        files=files,
        ms=int((monotonic() - start) * 1000),
        version=topdown.__version__,
    )
    reason = append_event(root, event)
    if reason is None:
        return []
    return [f"Topdown stop check: event log not written ({reason})."]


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
