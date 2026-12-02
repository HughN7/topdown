"""Pure record for one hook edit in the local event log (spec 7.1.5). Never carries finding text."""

from __future__ import annotations

from topdown.core.hook_config import BlockOn
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict

EDIT_EVENT = "edit"
STOP_EVENT = "stop"
STOP_CRASH_EVENT = "stop_crash"
# Every reported finding is judged "new" by the verdict (`_verdict` treats blocking and context as
# fresh); a touched-but-pre-existing finding in `block_on = "touched"` is listed the same way.
REPORTED_NEW = True


# [L2] The Decision Word For One Edit; None Means The File Was Not Checked
def edit_outcome(verdict: HookVerdict | None) -> str:
    if verdict is None:
        return "error"
    if verdict.blocking or verdict.syntax_blocked:
        return "blocked"
    if verdict.skipped or verdict.partial:
        return "partial"
    return "warned" if verdict.context else "clean"


# [L2] One Edit's Event Record: Decision, Counts, Skipped Phases, Block Mode, Timing (Never Text)
def edit_event(
    *,
    ts: str,
    rel_path: str,
    outcome: str,
    verdict: HookVerdict,
    legacy: int,
    ms: int,
    version: str,
    block_on: BlockOn = "new",
    session: str = "",
) -> dict[str, object]:
    listed = (*verdict.blocking, *verdict.context)
    record: dict[str, object] = {
        "ts": ts,
        "event": EDIT_EVENT,
        "file": rel_path,
        "outcome": outcome,
        "block_on": block_on,
        "new_block": [rule_key(entry) for entry in verdict.blocking],
        "warn": [rule_key(entry) for entry in verdict.context],
        "findings": [
            {
                "key": rule_key(entry),
                "path": entry.path,
                "line": entry.line,
                "symbol": entry.symbol,
                "level": entry.level,
                "new": REPORTED_NEW,
            }
            for entry in listed
        ],
        "legacy": legacy,  # pre-existing (HEAD-matched) findings, not shown by the hook
        "skipped": list(verdict.skipped),
        "ms": ms,
        "topdown": version,
    }
    if session:  # Why: Stop reads only its own session's edits across checkouts.
        record["session"] = session
    return record


# [L2] One End-Of-Turn Check's Event Record: Decision, Rule Keys, Files Judged, Timing (No Text)
def stop_event(
    *,
    ts: str,
    outcome: str,
    verdict: HookVerdict,
    files: int,
    ms: int,
    version: str,
    session: str = "",
    findings_hash: str = "",
    ignored_hash: str = "",
) -> dict[str, object]:
    record: dict[str, object] = {
        "ts": ts,
        "event": STOP_EVENT,
        "outcome": outcome,
        "new_block": [rule_key(entry) for entry in verdict.blocking],
        "warn": [rule_key(entry) for entry in verdict.context],
        "files": files,
        "legacy": verdict.preexisting,
        "ms": ms,
        "topdown": version,
    }
    if session:  # Why: a Stop clears only the edits of its own session.
        record["session"] = session
    if findings_hash and outcome == "blocked":  # Why: a hash on a clear stop would mean nothing
        record["findings_hash"] = findings_hash
    if (
        ignored_hash
    ):  # Why: the set of git-ignored sources this stop named, to say it once a session
        record["ignored_hash"] = ignored_hash
    return record


# [L3] Rule Key `RULE/category` (Bare `RULE` When The Finding Has No Category)
def rule_key(entry: Violation) -> str:
    return f"{entry.rule}/{entry.category}" if entry.category else entry.rule


# [L2] One Internal Stop Crash's Event Record: Exception Type And Short Message, Never A Path List
def stop_crash_event(*, ts: str, error: str, version: str) -> dict[str, object]:
    return {"ts": ts, "event": STOP_CRASH_EVENT, "error": error, "topdown": version}
