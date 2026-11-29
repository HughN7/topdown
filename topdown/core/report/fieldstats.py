"""Field statistics per rule key and the written promote/demote/cut thresholds (Task 2.1).

Pure: aggregates the event records, triage records and scan counts it is handed; no I/O. The
thresholds are the decision rules of solutions 2A, written down so refinements are not ad hoc.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import NamedTuple, TypedDict

from topdown.core.report.events import EDIT_EVENT
from topdown.core.report.level_proposal import findings_per_kloc
from topdown.core.rule_table import ROWS_BY_KEY, default_level

PROMOTE_MIN_TRIAGED = 30
PROMOTE_MAX_FP = 0.10
DEMOTE_MIN_TRIAGED = 20
DEMOTE_FP = 0.20
DEMOTE_REPEAT_BLOCK = 0.25
CUT_MEH = 0.50
MEDIAN_PERCENT = 50
P95_PERCENT = 95

FP_VERDICT = "fp"
MEH_VERDICT = "meh"
TRIAGE_VERDICTS = ("tp", FP_VERDICT, MEH_VERDICT)
BLOCKED_OUTCOME = "blocked"
PARTIAL_OUTCOME = "partial"
LEVEL_RANK = {"off": 0, "warn": 1, "block": 2}
RECOMMEND_PROMOTE = "promote to block"
RECOMMEND_DEMOTE = "demote to warn"
RECOMMEND_CUT = "cut or redesign"


# One line of .topdown/triage.jsonl (the Task 2.2 record shape). Only `rule` and `verdict` feed the
# statistics; the rest is carried so a record read back from the file matches this type unchanged.
class TriageRecord(TypedDict):
    rule: str
    path: str
    symbol: str
    line: int
    snippet: str
    verdict: str
    note: str


class RuleStats(NamedTuple):
    key: str
    findings: int
    per_kloc: float
    triaged: int
    fp_rate: float | None
    meh_rate: float | None
    blocks: int
    repeat_block_rate: float | None
    level: str
    recommendation: str


class FieldStats(NamedTuple):
    rules: tuple[RuleStats, ...]
    edits: int
    block_rate: float
    hook_ms_median: int
    hook_ms_p95: int
    partials: int
    waivers_per_kloc: float
    demoted_keys: tuple[str, ...]


class _Evidence(NamedTuple):
    verdicts: Counter[tuple[str, str]]
    blocks: Counter[str]
    repeats: Counter[str]


# [L0] Field Statistics For One Repo: Per-rule Rates, Hook Block And Timing, Waivers, Demotions
def compute_field_stats(
    *,
    events: Sequence[Mapping[str, object]],
    triage: Sequence[Mapping[str, object]],
    scan_counts: Mapping[str, int],
    kloc: float,
    waivers: int,
    levels: Mapping[str, str],
) -> FieldStats:
    edit_events = _edit_events(events)
    blocks, repeats = _block_tallies(edit_events)
    evidence = _Evidence(_verdict_tallies(triage), blocks, repeats)
    rules = tuple(
        _rule_stats(key, evidence=evidence, scan_counts=scan_counts, kloc=kloc, levels=levels)
        for key in _rule_keys(scan_counts, evidence, levels)
    )
    hook_ms = _hook_ms(edit_events)
    return FieldStats(
        rules=rules,
        edits=len(edit_events),
        block_rate=_block_rate(edit_events),
        hook_ms_median=_nearest_rank(hook_ms, MEDIAN_PERCENT),
        hook_ms_p95=_nearest_rank(hook_ms, P95_PERCENT),
        partials=_count_outcome(edit_events, PARTIAL_OUTCOME),
        waivers_per_kloc=findings_per_kloc(waivers, kloc),
        demoted_keys=_demoted_keys(levels),
    )


# [L1] One Rule's Rates And Its Written Recommendation (Empty When No Threshold Is Crossed)
def _rule_stats(
    key: str,
    *,
    evidence: _Evidence,
    scan_counts: Mapping[str, int],
    kloc: float,
    levels: Mapping[str, str],
) -> RuleStats:
    findings = scan_counts.get(key, 0)
    triaged = sum(evidence.verdicts[(key, verdict)] for verdict in TRIAGE_VERDICTS)
    fp_rate = _rate(evidence.verdicts[(key, FP_VERDICT)], triaged)
    meh_rate = _rate(evidence.verdicts[(key, MEH_VERDICT)], triaged)
    blocks = evidence.blocks[key]
    repeat_rate = _rate(evidence.repeats[key], blocks)
    level = levels.get(key, default_level(key))
    return RuleStats(
        key=key,
        findings=findings,
        per_kloc=findings_per_kloc(findings, kloc),
        triaged=triaged,
        fp_rate=fp_rate,
        meh_rate=meh_rate,
        blocks=blocks,
        repeat_block_rate=repeat_rate,
        level=level,
        recommendation=_recommendation(
            level,
            triaged=triaged,
            fp_rate=fp_rate,
            meh_rate=meh_rate,
            repeat_rate=repeat_rate,
            promotable=_row_promotable(key),
        ),
    )


# [L2] The One Written Recommendation For A Level: cut outranks demote and promote; off is inert
def _recommendation(
    level: str,
    *,
    triaged: int,
    fp_rate: float | None,
    meh_rate: float | None,
    repeat_rate: float | None,
    promotable: bool,
) -> str:
    if level == "off":
        return ""
    if _meets_cut_threshold(triaged, meh_rate):
        return RECOMMEND_CUT
    if level == "warn" and promotable and _meets_promote_threshold(triaged, fp_rate):
        return RECOMMEND_PROMOTE
    if level == "block" and _meets_demote_threshold(triaged, fp_rate, repeat_rate):
        return RECOMMEND_DEMOTE
    return ""


# [L3] Cut: At Least 20 Triaged And Over Half Are meh (True But Not Worth A Finding)
def _meets_cut_threshold(triaged: int, meh_rate: float | None) -> bool:
    return triaged >= DEMOTE_MIN_TRIAGED and meh_rate is not None and meh_rate > CUT_MEH


# [L3] Promote A warn Key: At Least 30 Triaged And False Positives At Or Under 10%
def _meets_promote_threshold(triaged: int, fp_rate: float | None) -> bool:
    return triaged >= PROMOTE_MIN_TRIAGED and fp_rate is not None and fp_rate <= PROMOTE_MAX_FP


# [L3] Demote A block Key: 20+ Triaged With False Positives Over 20%, Or Repeat-block Over 25%
def _meets_demote_threshold(triaged: int, fp_rate: float | None, repeat_rate: float | None) -> bool:
    noisy = triaged >= DEMOTE_MIN_TRIAGED and fp_rate is not None and fp_rate > DEMOTE_FP
    repeating = repeat_rate is not None and repeat_rate > DEMOTE_REPEAT_BLOCK
    return noisy or repeating


# [L2] Every Rule Key With Any Evidence: Scan Finding, Triage Verdict, Block Or Configured Level
def _rule_keys(
    scan_counts: Mapping[str, int], evidence: _Evidence, levels: Mapping[str, str]
) -> tuple[str, ...]:
    verdict_keys = {rule for rule, _verdict in evidence.verdicts}
    return tuple(sorted({*scan_counts, *verdict_keys, *evidence.blocks, *levels}))


# [L2] Count Of Each (rule, verdict) Over Triage Records; Empty Or Unknown Verdicts Are Not Triage
def _verdict_tallies(triage: Sequence[Mapping[str, object]]) -> Counter[tuple[str, str]]:
    tallies: Counter[tuple[str, str]] = Counter()
    for record in triage:
        rule = record.get("rule")
        verdict = record.get("verdict")
        if isinstance(rule, str) and isinstance(verdict, str) and verdict in TRIAGE_VERDICTS:
            tallies[(rule, verdict)] += 1
    return tallies


# [L2] Blocks And Repeat-blocks Per Key; A Repeat Is A Block Whose File's Last Edit Blocked It Too
def _block_tallies(
    edit_events: Sequence[Mapping[str, object]],
) -> tuple[Counter[str], Counter[str]]:
    blocks: Counter[str] = Counter()
    repeats: Counter[str] = Counter()
    last_blocked: dict[str, frozenset[str]] = {}
    for entry in edit_events:
        keys = frozenset(_string_items(entry.get("new_block")))
        blocks.update(keys)
        path = entry.get("file")
        if isinstance(path, str):
            repeats.update(keys & last_blocked.get(path, frozenset()))
            last_blocked[path] = keys
    return blocks, repeats


# [L2] Only Edit Events Count Toward Edits, Blocks, Partials And Hook Time; Stop Events Do Not
def _edit_events(events: Sequence[Mapping[str, object]]) -> tuple[Mapping[str, object], ...]:
    return tuple(entry for entry in events if entry.get("event") == EDIT_EVENT)


# [L2] Hook Block Rate: Blocked Edits Over All Edits (0.0 When There Were No Edits)
def _block_rate(edit_events: Sequence[Mapping[str, object]]) -> float:
    blocked = _count_outcome(edit_events, BLOCKED_OUTCOME)
    return blocked / len(edit_events) if edit_events else 0.0


# [L2] Hook Times In Milliseconds Of The Edit Events, Sorted (Non-integer Times Are Skipped)
def _hook_ms(edit_events: Sequence[Mapping[str, object]]) -> list[int]:
    times = [entry.get("ms") for entry in edit_events]
    return sorted(
        millis for millis in times if isinstance(millis, int) and not isinstance(millis, bool)
    )


# [L2] Nearest-rank Percentile Of Sorted Times (0 Without Samples)
def _nearest_rank(sorted_times: Sequence[int], percent: int) -> int:
    if not sorted_times:
        return 0
    rank = max(1, math.ceil(len(sorted_times) * percent / 100))
    return sorted_times[rank - 1]


# [L2] Keys Whose Configured Level Sits Below The Table Default (block above warn above off)
def _demoted_keys(levels: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(sorted(key for key, level in levels.items() if _is_below_default(key, level)))


# [L3] True When A Configured Level Ranks Below The Key's Table Default
def _is_below_default(key: str, level: str) -> bool:
    rank = LEVEL_RANK.get(level)
    return rank is not None and rank < LEVEL_RANK[default_level(key)]


# [L3] Row May Be Promoted Unless Its Table Row Says promotable = False (*-target rows never are)
def _row_promotable(key: str) -> bool:
    row = ROWS_BY_KEY.get(key)
    return row is None or row.promotable


# [L3] Share Of A Total (None When Nothing Was Counted, So A Zero Denominator Never Divides)
def _rate(part: int, total: int) -> float | None:
    return part / total if total else None


# [L3] Edit Events Whose Outcome Is The Given Word
def _count_outcome(edit_events: Sequence[Mapping[str, object]], outcome: str) -> int:
    return sum(1 for entry in edit_events if entry.get("outcome") == outcome)


# [L3] The Text Items Of A JSON List Field (Anything Else Reads As Empty)
def _string_items(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]
