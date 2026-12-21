"""Triage sampling and the triage-line reader for `topdown triage --sample` (Task 2.2).

Pure: chooses which findings a reviewer judges next and reads back what they judged; no I/O. The
shell reads and appends `.topdown/triage.jsonl`.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from functools import partial
from typing import NamedTuple

from topdown.core.models import RuleSpec, Violation
from topdown.core.report.baseline import normalize_baseline_message
from topdown.core.report.fieldstats import TRIAGE_VERDICTS, TriageRecord

VERDICT_CAP_PER_KEY = 30
SNIPPET_CONTEXT_LINES = 1
ACCEPTED_VERDICTS = ("", *TRIAGE_VERDICTS)
TriageIdentity = tuple[str, str, str] | tuple[str, str, str, str]


class TriageCandidate(NamedTuple):
    key: str
    path: str
    symbol: str
    line: int
    message: str = ""


# At Most `per_key` Fresh Candidates Per Rule Key (One Key When Asked), By Key Then Seed
# Rank
def sample_candidates(
    candidates: Sequence[TriageCandidate],
    *,
    existing: frozenset[TriageIdentity],
    per_key: int,
    rule: str | None,
    seed: int,
    verdicts_per_rule: Mapping[str, int],
) -> list[TriageCandidate]:
    fresh = _fresh(candidates, existing=existing, rule=rule, verdicts_per_rule=verdicts_per_rule)
    by_key: dict[str, list[TriageCandidate]] = {}
    for candidate in fresh:
        by_key.setdefault(candidate.key, []).append(candidate)
    picked: list[TriageCandidate] = []
    for key in sorted(by_key):
        ranked = sorted(by_key[key], key=partial(_seeded_rank, seed))
        picked.extend(ranked[: max(per_key, 0)])
    return picked


# Triage Records Read Back From Their Lines, Plus How Many Non-blank Lines Were Unparsable
def parse_triage_lines(lines: Sequence[str]) -> tuple[tuple[dict[str, object], ...], int]:
    records: list[dict[str, object]] = []
    skipped = 0
    for line in lines:
        if not line.strip():
            continue
        record = _parse_record(line)
        if record is None:
            skipped += 1
            continue
        records.append(record)
    return tuple(records), skipped


# The Finding's Line Plus One Line Either Side (1-based Line, Clamped To The Source)
def snippet_around(source: str, line: int) -> str:
    lines = source.splitlines()
    start = max(line - 1 - SNIPPET_CONTEXT_LINES, 0)
    return "\n".join(lines[start : line + SNIPPET_CONTEXT_LINES])


# Every Finding Listed In The Event Log's Records, In Log Order (Malformed Entries Skipped)
def candidates_from_events(events: Sequence[Mapping[str, object]]) -> tuple[TriageCandidate, ...]:
    candidates: list[TriageCandidate] = []
    for event in events:
        candidates.extend(_event_candidates(event))
    return tuple(candidates)


# The Candidate For One Violation, Keyed `RULE` Or `RULE/category` As The Rule Table Does
def candidate_from_violation(violation: Violation) -> TriageCandidate:
    key = RuleSpec(violation.rule, violation.category).key
    return TriageCandidate(
        key=key,
        path=violation.path,
        symbol=violation.symbol,
        line=violation.line,
        message=normalize_baseline_message(violation.message),
    )


# Judged Records (Verdict tp, fp or meh) Per Rule Key; Unjudged Records Are Not Counted
def verdict_counts(records: Sequence[Mapping[str, object]]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for record in records:
        rule = record.get("rule")
        if isinstance(rule, str) and record.get("verdict") in TRIAGE_VERDICTS:
            counts[rule] += 1
    return dict(counts)


# The (path, key, symbol[, normalized message]) Of Every Record Already In The Triage File
def existing_identities(records: Sequence[Mapping[str, object]]) -> frozenset[TriageIdentity]:
    identities: set[TriageIdentity] = set()
    for record in records:
        path, rule, symbol = record.get("path"), record.get("rule"), record.get("symbol")
        if not (isinstance(path, str) and isinstance(rule, str) and isinstance(symbol, str)):
            continue
        message = record.get("message")
        if isinstance(message, str) and message:
            identities.add((path, rule, symbol, normalize_baseline_message(message)))
        else:
            identities.add((path, rule, symbol))
    return frozenset(identities)


# One Unjudged Triage.jsonl Record For A Candidate (Verdict And Note Start Empty)
def triage_record(candidate: TriageCandidate, snippet: str) -> dict[str, object]:
    record: dict[str, object] = dict(
        TriageRecord(
            rule=candidate.key,
            path=candidate.path,
            symbol=candidate.symbol,
            line=candidate.line,
            snippet=snippet,
            verdict="",
            note="",
        )
    )
    if candidate.message:
        record["message"] = candidate.message
    return record


# Candidates Not Yet In The Triage File, Of The Asked Rule, Under The Verdict Cap
def _fresh(
    candidates: Sequence[TriageCandidate],
    *,
    existing: frozenset[TriageIdentity],
    rule: str | None,
    verdicts_per_rule: Mapping[str, int],
) -> list[TriageCandidate]:
    seen: set[TriageIdentity] = set(existing)
    fresh: list[TriageCandidate] = []
    for candidate in candidates:
        if not _wanted(candidate, rule=rule, verdicts_per_rule=verdicts_per_rule):
            continue
        # Legacy records omit `message`, so a 3-tuple in `existing` suppresses re-sampling them.
        legacy_id = (candidate.path, candidate.key, candidate.symbol)
        identity: TriageIdentity = (
            (*legacy_id, candidate.message) if candidate.message else legacy_id
        )
        if identity in seen or legacy_id in existing:
            continue
        seen.add(identity)
        fresh.append(candidate)
    return fresh


# The Candidates Of One Event's `findings` List (Entries That Are Not Findings Skipped)
def _event_candidates(event: Mapping[str, object]) -> list[TriageCandidate]:
    findings = event.get("findings")
    if not isinstance(findings, list):
        return []
    converted = (_candidate_from_finding(finding) for finding in findings)
    return [candidate for candidate in converted if candidate is not None]


# One Finding Entry As A Candidate; None When Its key, path, symbol Or line Is Not Usable
def _candidate_from_finding(finding: object) -> TriageCandidate | None:
    if not isinstance(finding, dict):
        return None
    key, path = finding.get("key"), finding.get("path")
    symbol, line = finding.get("symbol"), finding.get("line")
    if not (isinstance(key, str) and isinstance(path, str) and isinstance(symbol, str)):
        return None
    if not isinstance(line, int) or isinstance(line, bool):
        return None
    return TriageCandidate(key=key, path=path, symbol=symbol, line=line)


# True When The Candidate Is The Asked Rule (Or Any Rule) And Its Key Is Under The Cap
def _wanted(
    candidate: TriageCandidate, *, rule: str | None, verdicts_per_rule: Mapping[str, int]
) -> bool:
    if rule is not None and candidate.key != rule:
        return False
    return verdicts_per_rule.get(candidate.key, 0) < VERDICT_CAP_PER_KEY


# Sort Token For A Seed: SHA-256 Of The Seed And The Candidate, Stable Across Runs
def _seeded_rank(seed: int, candidate: TriageCandidate) -> str:
    fields: list[object] = [seed, candidate.key, candidate.path, candidate.symbol, candidate.line]
    if candidate.message:
        fields.append(candidate.message)
    text = "\x1f".join(str(field) for field in fields)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# One Triage Object From A Line; None When It Is Not A JSON Object With A Known Verdict
def _parse_record(line: str) -> dict[str, object] | None:
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict) or value.get("verdict") not in ACCEPTED_VERDICTS:
        return None
    return value
