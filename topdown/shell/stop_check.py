"""End-of-turn check (`topdown hook --event stop`): findings new since HEAD over changed files."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import topdown
from topdown.core.config import TopdownConfig
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import edit_outcome, stop_event
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell import runner, stop_judge
from topdown.shell.event_log import append_event, utc_timestamp
from topdown.shell.git import changed_since_base, memoized_git_roots
from topdown.shell.hook_basis import base_ref_for
from topdown.shell.hook_report import MAX_VIOLATION_LINES, OVERFLOW, cap_lines, per_rule_lines
from topdown.shell.runner import CONFIG_FILENAME, find_config_path

HEADER = "Topdown end-of-turn check:"
CONFIG_BLOCK = (
    "Topdown end-of-turn check: {error} The project config must parse before the turn can end."
)
MAX_WARN_LINES = 3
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
    if payload.get("stop_hook_active") is True:
        return EXIT_OK  # Why: the stop already blocked once this turn; never loop the agent.
    try:
        with memoized_git_roots():
            return _check(payload)
    except Exception as exc:  # Why: our own bug must never block the agent from finishing.
        return _say([f"Topdown stop check crashed: {type(exc).__name__}: {exc}"])


# [L1] Judge Changed Files Against The Base Under The Stricter Config, And Report
def _check(payload: dict[str, object]) -> int:
    start = monotonic()
    raw_cwd = payload.get("cwd")
    cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd.strip() else Path.cwd()
    config_path = find_config_path(cwd)
    if config_path is None:
        return EXIT_OK
    root = config_path.parent  # Why: the agent's cwd follows its `cd`; the config governs the repo.
    config, config_error = runner.load_effective_config(root, config_path)
    if config_error is not None:
        return _config_block(config_error)
    base = base_ref_for(root)
    changed, change_error = changed_since_base(root.resolve(), base)
    if changed is None:
        return _quiet(change_error)
    bad = _changed_config_error(changed)
    if bad is not None:
        return _config_block(bad)
    sources = frozenset(
        path
        for path in changed
        if spec_for_path(str(path)) is not None or is_svelte_path(str(path))
    )
    if not sources:
        return _emit(_Judged(_EMPTY, "", 0), _log(config, root, _EMPTY, files=0, start=start))
    judgement, reason = stop_judge.judge_changed(root.resolve(), base, sources)
    if judgement is None:
        return _quiet(reason)
    judged = _Judged(judgement.verdict, judgement.trade, judgement.files)
    return _emit(judged, _log(config, root, judged.verdict, files=judged.files, start=start))


# [L3] The First Load Error Among The Changed topdown.toml Files (None When Every One Parses)
def _changed_config_error(changed: frozenset[Path]) -> str | None:
    for path in sorted(changed):
        if path.name != CONFIG_FILENAME or not path.is_file():
            continue
        _, error = runner.load_effective_config(path.parent, path)
        if error is not None:
            return error
    return None


# [L2] An Unreadable Project Config Blocks The Turn: Nothing could be judged under it
def _config_block(error: str) -> int:
    print(CONFIG_BLOCK.format(error=error.rstrip()), file=sys.stderr)
    return EXIT_BLOCK


# [L2] Report: Block (2, Stderr) Only On A New block Finding Or An Introduced Syntax Error
def _emit(judged: _Judged, extra: Sequence[str]) -> int:
    verdict = judged.verdict
    warns = per_rule_lines(verdict.context)[:MAX_WARN_LINES]  # Why: the trade line is never cut.
    trade = [judged.trade] if judged.trade else []
    tail = [*warns, *trade, *verdict.notices, *extra]
    if verdict.blocking or verdict.syntax_blocked:
        listed = cap_lines(per_rule_lines(verdict.blocking), MAX_VIOLATION_LINES, OVERFLOW)
        print("\n".join([HEADER, *listed, *tail]), file=sys.stderr)
        return EXIT_BLOCK
    return _say(tail)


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
