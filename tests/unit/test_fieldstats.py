"""Pins field statistics and the written promote/demote/cut thresholds (Task 2.1, spec 7.2.2)."""

from __future__ import annotations

import unittest
from collections.abc import Mapping, Sequence

from topdown.core.report.fieldstats import (
    FieldStats,
    RuleStats,
    TriageRecord,
    compute_field_stats,
)

NESTING = "CANON-05/nesting-depth"
VAGUE = "LLM-03/vague-name"
ORDER = "CANON-01/order"
FN_TARGET = "CANON-01/fn-target"


def _records(key: str, verdict: str, count: int) -> list[TriageRecord]:
    return [
        TriageRecord(
            rule=key,
            path=f"file_{verdict}_{index}.py",
            symbol=f"symbol_{index}",
            line=index + 1,
            snippet="",
            verdict=verdict,
            note="",
        )
        for index in range(count)
    ]


def _triage(key: str, *, tp: int = 0, fp: int = 0, meh: int = 0) -> list[TriageRecord]:
    return [*_records(key, "tp", tp), *_records(key, "fp", fp), *_records(key, "meh", meh)]


def _edit(
    path: str, *, blocked: Sequence[str] = (), outcome: str = "clean", ms: int = 10
) -> dict[str, object]:
    return {
        "ts": "2026-11-28T00:00:00Z",
        "event": "edit",
        "file": path,
        "outcome": "blocked" if blocked else outcome,
        "block_on": "new",
        "new_block": list(blocked),
        "warn": [],
        "findings": [],
        "legacy": 0,
        "skipped": [],
        "ms": ms,
        "topdown": "test",
    }


def _stats(
    *,
    events: Sequence[Mapping[str, object]] = (),
    triage: Sequence[Mapping[str, object]] = (),
    scan_counts: Mapping[str, int] | None = None,
    kloc: float = 1.0,
    waivers: int = 0,
    levels: Mapping[str, str] | None = None,
) -> FieldStats:
    return compute_field_stats(
        events=events,
        triage=triage,
        scan_counts=scan_counts or {},
        kloc=kloc,
        waivers=waivers,
        levels=levels or {},
    )


def _rule(stats: FieldStats, key: str) -> RuleStats:
    matches = [rule for rule in stats.rules if rule.key == key]
    assert len(matches) == 1, f"expected one row for {key}"
    return matches[0]


class DemoteTests(unittest.TestCase):
    def test_demote_on_fp(self) -> None:
        stats = _stats(triage=_triage(NESTING, tp=15, fp=5), levels={NESTING: "block"})
        rule = _rule(stats, NESTING)
        self.assertEqual(rule.triaged, 20)
        self.assertAlmostEqual(rule.fp_rate, 0.25)
        self.assertEqual(rule.recommendation, "demote to warn")

    def test_no_demote_under_20(self) -> None:
        stats = _stats(triage=_triage(NESTING, tp=9, fp=10), levels={NESTING: "block"})
        self.assertEqual(_rule(stats, NESTING).recommendation, "")

    def test_fp_exactly_twenty_percent_is_not_demoted(self) -> None:
        stats = _stats(triage=_triage(NESTING, tp=16, fp=4), levels={NESTING: "block"})
        self.assertEqual(_rule(stats, NESTING).recommendation, "")

    def test_repeat_block_rate_demotes(self) -> None:
        events = [_edit("a.py", blocked=[NESTING]) for _ in range(20)]
        stats = _stats(events=events, levels={NESTING: "block"})
        rule = _rule(stats, NESTING)
        self.assertEqual(rule.blocks, 20)
        self.assertAlmostEqual(rule.repeat_block_rate, 19 / 20)
        self.assertEqual(rule.recommendation, "demote to warn")

    def test_no_repeat_demote_under_20_blocks(self) -> None:
        events = [_edit("a.py", blocked=[NESTING]) for _ in range(19)]
        stats = _stats(events=events, levels={NESTING: "block"})
        rule = _rule(stats, NESTING)
        self.assertEqual(rule.blocks, 19)
        self.assertAlmostEqual(rule.repeat_block_rate, 18 / 19)
        self.assertEqual(rule.recommendation, "")

    def test_repeat_rate_exactly_twenty_five_percent_is_not_demoted(self) -> None:
        # 5 repeats out of 20 blocks (0.25): alternating clean edits separate the first 14 blocks,
        # then 6 consecutive blocks on a.py produce 5 repeats.
        events: list[dict[str, object]] = []
        for _ in range(14):
            events.append(_edit("a.py", blocked=[NESTING]))
            events.append(_edit("a.py"))
        events.extend(_edit("a.py", blocked=[NESTING]) for _ in range(6))
        rule = _rule(_stats(events=events, levels={NESTING: "block"}), NESTING)
        self.assertEqual(rule.blocks, 20)
        self.assertAlmostEqual(rule.repeat_block_rate, 0.25)
        self.assertEqual(rule.recommendation, "")

    def test_repeat_block_rate_counts_same_file_only(self) -> None:
        events = [
            _edit("a.py", blocked=[NESTING]),
            _edit("b.py", blocked=[NESTING]),
            _edit("a.py", blocked=[NESTING]),
        ]
        rule = _rule(_stats(events=events, levels={NESTING: "block"}), NESTING)
        self.assertEqual(rule.blocks, 3)
        self.assertAlmostEqual(rule.repeat_block_rate, 1 / 3)

    def test_clean_edit_breaks_the_repeat_chain(self) -> None:
        events = [
            _edit("a.py", blocked=[NESTING]),
            _edit("a.py"),
            _edit("a.py", blocked=[NESTING]),
        ]
        rule = _rule(_stats(events=events, levels={NESTING: "block"}), NESTING)
        self.assertEqual(rule.blocks, 2)
        self.assertEqual(rule.repeat_block_rate, 0.0)

    def test_repeat_rate_is_none_without_blocks(self) -> None:
        rule = _rule(_stats(levels={NESTING: "block"}, scan_counts={NESTING: 4}), NESTING)
        self.assertIsNone(rule.repeat_block_rate)
        self.assertEqual(rule.recommendation, "")


class PromoteTests(unittest.TestCase):
    def test_promote_warn(self) -> None:
        stats = _stats(triage=_triage(VAGUE, tp=27, fp=3), levels={VAGUE: "warn"})
        rule = _rule(stats, VAGUE)
        self.assertEqual(rule.triaged, 30)
        self.assertEqual(rule.recommendation, "promote to block")

    def test_no_promote_over_ten_percent_fp(self) -> None:
        stats = _stats(triage=_triage(VAGUE, tp=26, fp=4), levels={VAGUE: "warn"})
        self.assertEqual(_rule(stats, VAGUE).recommendation, "")

    def test_no_promote_under_30_triaged(self) -> None:
        stats = _stats(triage=_triage(VAGUE, tp=29), levels={VAGUE: "warn"})
        self.assertEqual(_rule(stats, VAGUE).recommendation, "")

    def test_default_warn_key_is_promotable_without_config(self) -> None:
        stats = _stats(triage=_triage(VAGUE, tp=30))
        self.assertEqual(_rule(stats, VAGUE).level, "warn")
        self.assertEqual(_rule(stats, VAGUE).recommendation, "promote to block")


class TargetRowTests(unittest.TestCase):
    def test_target_row_is_never_promoted(self) -> None:
        # fn-target is promotable = False: 30 clean triaged findings still get no promote.
        stats = _stats(triage=_triage(FN_TARGET, tp=30), levels={FN_TARGET: "warn"})
        rule = _rule(stats, FN_TARGET)
        self.assertEqual(rule.triaged, 30)
        self.assertEqual(rule.recommendation, "")

    def test_target_row_can_still_be_demoted(self) -> None:
        stats = _stats(triage=_triage(FN_TARGET, tp=15, fp=5), levels={FN_TARGET: "block"})
        self.assertEqual(_rule(stats, FN_TARGET).recommendation, "demote to warn")

    def test_target_row_can_still_be_cut(self) -> None:
        stats = _stats(triage=_triage(FN_TARGET, tp=9, meh=11), levels={FN_TARGET: "warn"})
        self.assertEqual(_rule(stats, FN_TARGET).recommendation, "cut or redesign")


class CutTests(unittest.TestCase):
    def test_cut_on_meh(self) -> None:
        stats = _stats(triage=_triage(VAGUE, tp=9, meh=11), levels={VAGUE: "warn"})
        rule = _rule(stats, VAGUE)
        self.assertAlmostEqual(rule.meh_rate, 0.55)
        self.assertEqual(rule.recommendation, "cut or redesign")

    def test_exactly_half_meh_is_not_cut(self) -> None:
        stats = _stats(triage=_triage(VAGUE, tp=10, meh=10), levels={VAGUE: "warn"})
        self.assertEqual(_rule(stats, VAGUE).recommendation, "")

    def test_cut_outranks_demote(self) -> None:
        stats = _stats(triage=_triage(NESTING, tp=0, fp=6, meh=14), levels={NESTING: "block"})
        self.assertEqual(_rule(stats, NESTING).recommendation, "cut or redesign")

    def test_off_key_gets_no_recommendation(self) -> None:
        stats = _stats(triage=_triage(NESTING, fp=20), levels={NESTING: "off"})
        self.assertEqual(_rule(stats, NESTING).recommendation, "")


class DemotedKeysTests(unittest.TestCase):
    def test_configured_level_below_default_is_demoted(self) -> None:
        stats = _stats(levels={ORDER: "warn", VAGUE: "off"})
        self.assertEqual(stats.demoted_keys, (ORDER, VAGUE))

    def test_level_at_default_or_above_is_not_demoted(self) -> None:
        stats = _stats(levels={NESTING: "warn", VAGUE: "warn", ORDER: "block"})
        self.assertEqual(stats.demoted_keys, ())


class RateAndTimingTests(unittest.TestCase):
    def test_hook_ms_percentiles(self) -> None:
        events = [_edit("a.py", ms=ms) for ms in range(1, 21)]
        stats = _stats(events=events)
        self.assertEqual(stats.hook_ms_median, 10)
        self.assertEqual(stats.hook_ms_p95, 19)

    def test_hook_ms_is_zero_without_edits(self) -> None:
        stats = _stats()
        self.assertEqual((stats.hook_ms_median, stats.hook_ms_p95), (0, 0))

    def test_block_rate_partials_and_stop_events(self) -> None:
        stop_event = {**_edit("a.py", blocked=[NESTING]), "event": "stop"}
        events = [
            _edit("a.py", blocked=[NESTING]),
            _edit("b.py", outcome="partial"),
            _edit("c.py"),
            _edit("d.py"),
            stop_event,
        ]
        stats = _stats(events=events)
        self.assertEqual(stats.edits, 4)
        self.assertAlmostEqual(stats.block_rate, 0.25)
        self.assertEqual(stats.partials, 1)

    def test_block_rate_is_zero_without_edits(self) -> None:
        self.assertEqual(_stats().block_rate, 0.0)

    def test_waivers_per_kloc(self) -> None:
        self.assertAlmostEqual(_stats(waivers=3, kloc=2.0).waivers_per_kloc, 1.5)
        self.assertEqual(_stats(waivers=3, kloc=0.0).waivers_per_kloc, 0.0)

    def test_per_kloc_from_scan_counts(self) -> None:
        rule = _rule(_stats(scan_counts={NESTING: 10}, kloc=2.0, levels={NESTING: "warn"}), NESTING)
        self.assertEqual(rule.findings, 10)
        self.assertAlmostEqual(rule.per_kloc, 5.0)

    def test_unknown_or_empty_verdicts_are_not_counted(self) -> None:
        records: list[Mapping[str, object]] = [
            {"rule": NESTING, "verdict": ""},
            {"rule": NESTING, "verdict": "maybe"},
        ]
        rule = _rule(_stats(triage=records, levels={NESTING: "block"}), NESTING)
        self.assertEqual(rule.triaged, 0)
        self.assertIsNone(rule.fp_rate)


if __name__ == "__main__":
    unittest.main()
