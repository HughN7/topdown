"""Identity of one Stop's blocking findings, so a repeated block can print a short form (item 4).

Pure: the caller reads the event log. The hash only decides how much text is printed; the exit
code, the findings and the count never depend on it, so a forged hash can at worst shorten text.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

from topdown.core.models import Violation, format_rule_label
from topdown.core.report.events import STOP_EVENT, rule_key

BLOCKED = "blocked"
FIELD_SEP = "\x1f"
RECORD_SEP = "\x1e"
HINT_SEP = " -> "
PARTIAL_MARK = "\x1d+"
SAME_FINDINGS = "same {count} {noun} as the last blocked Stop"


# [L1] Hash Of The Findings' (path, rule key, symbol, line, level, message without its hint),
# Sorted; A Shifted Line, A Changed Measurement Or A New Level Differs
def findings_hash(findings: Sequence[Violation]) -> str:
    records = sorted(
        FIELD_SEP.join(
            (
                entry.path,
                rule_key(entry),
                entry.symbol,
                str(entry.line),
                entry.level,
                entry.message.split(HINT_SEP, 1)[0],
            )
        )
        for entry in findings
    )
    return hashlib.sha256(RECORD_SEP.join(records).encode("utf-8")).hexdigest()


# [L1] Every `path:line [RULE/cat]` Without Hint Text, Then The Count Of Same Findings
def same_findings_lines(findings: Sequence[Violation]) -> list[str]:
    lines = [
        f"{entry.path}:{entry.line} {format_rule_label(entry.rule, entry.category)}"
        for entry in findings
    ]
    noun = "finding" if len(findings) == 1 else "findings"
    return [*lines, SAME_FINDINGS.format(count=len(findings), noun=noun)]


# [L1] True Only When This Session's Last Stop Event Blocked With The Same Findings Hash
def repeated_block(events: Iterable[dict[str, object]], session: str, current_hash: str) -> bool:
    last = _last_stop(events, session)
    if last is None or not current_hash or last.get("outcome") != BLOCKED:
        return False
    logged = last.get("findings_hash")
    return isinstance(logged, str) and logged == current_hash


# [L1] Hash Of The Sorted Paths Of The Git-Ignored Source Files The Stop Did Not Check (Plus Whether
# The Listing Was Complete)
def ignored_hash(paths: Iterable[str], *, complete: bool = True) -> str:
    body = RECORD_SEP.join(sorted(paths)) + ("" if complete else PARTIAL_MARK)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# [L1] True When This Session's Last Stop Event Logged The Same Ignored Set (Forged: Hides Text)
def ignored_unchanged(events: Iterable[dict[str, object]], session: str, digest: str) -> bool:
    last = _last_stop(events, session)
    logged = None if last is None else last.get("ignored_hash")
    return isinstance(logged, str) and logged == digest


# [L3] The Last Stop Event Of A Session In File Order (Not By Timestamp, So A Forged `ts` Is Moot)
def _last_stop(events: Iterable[dict[str, object]], session: str) -> dict[str, object] | None:
    if not session:
        return None
    last: dict[str, object] | None = None
    for event in events:
        if event.get("event") == STOP_EVENT and event.get("session") == session:
            last = event
    return last
