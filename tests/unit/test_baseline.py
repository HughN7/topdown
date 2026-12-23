"""Pins for the pure, line-number-normalized baseline ratchet (Task 1A, Review Focus #3)."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from topdown.core.models import Violation
from topdown.core.report import baseline
from topdown.shell.check_options import ACCEPT_NEW_NEEDS_WRITE
from topdown.shell.init_finish import CI_RATCHET_COMMAND, CI_RATCHET_NOTE

ROOT_DIR = Path(__file__).resolve().parents[2]
ORDER_ONE = "def leaf() -> int:\n    return 1\n\n\ndef caller() -> int:\n    return leaf()\n"
ORDER_TWO = (
    ORDER_ONE
    + "\n\ndef leaf_two() -> int:\n    return 2\n"
    + "\n\ndef caller_two() -> int:\n    return leaf_two()\n"
)
ORDER = (
    "'run' calls 'load' defined above it (line {n}) "
    "-> move 'load' below 'run' for callers-first order."
)
DUP = "Function 'b' duplicates leaf helper 'a' (line {n}); reuse the existing helper."


def order_violation(line: int, callee_line: int, path: str = "pkg/a.py") -> Violation:
    return Violation(path, line, "CANON-01", ORDER.format(n=callee_line))


class MessageNormalizationTests(unittest.TestCase):
    def test_paren_line_references_are_stripped(self) -> None:
        self.assertEqual(
            baseline.normalize_baseline_message(ORDER.format(n=42)),
            "'run' calls 'load' defined above it "
            "-> move 'load' below 'run' for callers-first order.",
        )

    def test_bare_line_references_become_placeholders(self) -> None:
        self.assertEqual(
            baseline.normalize_baseline_message("declared at line 19 and line 20"),
            "declared at line <N> and line <N>",
        )
        self.assertEqual(baseline.normalize_baseline_message("pipeline 7 ok"), "pipeline 7 ok")

    def test_path_normalization_is_pure_posix(self) -> None:
        self.assertEqual(baseline.normalize_baseline_path("src\\pkg\\a.py"), "src/pkg/a.py")
        self.assertEqual(baseline.normalize_baseline_path("./src//a.py"), "src/a.py")

    def test_module_has_no_filesystem_or_os_access(self) -> None:
        source = Path(baseline.__file__).read_text(encoding="utf-8")
        imported = {
            alias.name.split(".")[0]
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        from_imported = {
            node.module or ""
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.ImportFrom)
        }
        self.assertFalse(imported & {"os", "io", "shutil", "tempfile", "json"})
        self.assertNotIn("pathlib", from_imported - {"pathlib"})
        self.assertNotIn(".read_text(", source)
        self.assertNotIn("open(", source)
        self.assertNotIn(".resolve(", source)


class PayloadAndFilterTests(unittest.TestCase):
    def test_payload_is_sorted_versioned_and_aggregated(self) -> None:
        payload = baseline.build_baseline_payload(
            [
                order_violation(10, 3, "pkg\\b.py"),
                order_violation(12, 3, "pkg/a.py"),
                order_violation(30, 20, "pkg/a.py"),
            ]
        )
        entries = payload["entries"]
        self.assertEqual(payload["version"], 3)
        self.assertIsInstance(entries, list)
        assert isinstance(entries, list)
        self.assertEqual([e["path"] for e in entries], ["pkg/a.py", "pkg/b.py"])
        self.assertEqual([e["count"] for e in entries], [2, 1])
        self.assertEqual(
            entries[0]["message"], baseline.normalize_baseline_message(ORDER.format(n=3))
        )

    def test_shifted_line_numbers_stay_suppressed(self) -> None:
        recorded = baseline.build_baseline_payload([order_violation(10, 3)])
        counts, error = baseline.parse_baseline_counts(recorded)
        self.assertIsNone(error)
        assert counts is not None
        shifted = order_violation(25, 18)
        result = baseline.filter_with_baseline([shifted], counts)
        self.assertEqual((result.remaining, result.suppressed_count), ([], 1))

    def test_duplicate_leaf_messages_survive_unrelated_shifts(self) -> None:
        old = Violation("a.py", 40, "LLM-08", DUP.format(n=19), "duplicate-leaf")
        new = Violation("a.py", 61, "LLM-08", DUP.format(n=33), "duplicate-leaf")
        counts, _ = baseline.parse_baseline_counts(baseline.build_baseline_payload([old]))
        assert counts is not None
        self.assertEqual(baseline.filter_with_baseline([new], counts).remaining, [])

    def test_symbol_keyed_entries_survive_message_changes(self) -> None:
        old = Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="A.f")
        new = Violation("a.py", 40, "CANON-01", ORDER.format(n=9) + " more", "order", symbol="A.f")
        other = Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="A.g")
        payload = baseline.build_baseline_payload([old])
        self.assertEqual(payload["entries"][0]["symbol"], "A.f")
        counts, _ = baseline.parse_baseline_counts(payload)
        assert counts is not None
        result = baseline.filter_with_baseline([new, other], counts)
        self.assertEqual((len(result.remaining), result.suppressed_count), (1, 1))
        self.assertEqual(result.remaining[0].symbol, "A.g")

    def test_shifted_symbol_with_unchanged_message_stays_suppressed(self) -> None:
        old = Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="f")
        shifted = Violation("a.py", 9, "CANON-01", ORDER.format(n=3), "order", symbol="f/1")
        counts, _ = baseline.parse_baseline_counts(baseline.build_baseline_payload([old]))
        assert counts is not None
        result = baseline.filter_with_baseline([shifted], counts)
        self.assertEqual((result.remaining, result.suppressed_count), ([], 1))

    def test_message_fallback_consumes_the_symbol_entry_budget(self) -> None:
        old = Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="f")
        shifted = Violation("a.py", 9, "CANON-01", ORDER.format(n=3), "order", symbol="f#2")
        same = Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="f")
        counts, _ = baseline.parse_baseline_counts(baseline.build_baseline_payload([old]))
        assert counts is not None
        result = baseline.filter_with_baseline([shifted, same], counts)
        self.assertEqual((len(result.remaining), result.suppressed_count), (1, 1))

    def test_v1_baseline_still_suppresses_symbolled_findings(self) -> None:
        payload = {
            "version": 1,
            "entries": [
                {
                    "path": "pkg/a.py",
                    "rule": "CANON-01",
                    "category": "",
                    "message": ORDER.format(n=3),
                    "count": 1,
                }
            ],
        }
        counts, error = baseline.parse_baseline_counts(payload)
        self.assertIsNone(error)
        assert counts is not None
        found = order_violation(10, 3)
        symbolled = Violation(
            found.path, found.line, found.rule, found.message, found.category, symbol="A.f"
        )
        self.assertEqual(baseline.filter_with_baseline([symbolled], counts).suppressed_count, 1)

    def test_multiset_budget_allows_only_recorded_count(self) -> None:
        payload = baseline.build_baseline_payload([order_violation(10, 3), order_violation(20, 3)])
        counts, _ = baseline.parse_baseline_counts(payload)
        assert counts is not None
        extra = [order_violation(n, 3) for n in (11, 21, 31)]
        result = baseline.filter_with_baseline(extra, counts)
        self.assertEqual(result.suppressed_count, 2)
        self.assertEqual([v.line for v in result.remaining], [31])

    def test_different_path_rule_or_category_is_not_suppressed(self) -> None:
        counts, _ = baseline.parse_baseline_counts(
            baseline.build_baseline_payload([order_violation(10, 3)])
        )
        assert counts is not None
        other_path = order_violation(10, 3, "pkg/other.py")
        other_cat = Violation("pkg/a.py", 10, "CANON-01", ORDER.format(n=3), "x")
        result = baseline.filter_with_baseline([other_path, other_cat], counts)
        self.assertEqual(len(result.remaining), 2)

    def test_windows_separators_match_posix_entries(self) -> None:
        counts, _ = baseline.parse_baseline_counts(
            baseline.build_baseline_payload([order_violation(10, 3, "pkg/a.py")])
        )
        assert counts is not None
        result = baseline.filter_with_baseline([order_violation(10, 3, "pkg\\a.py")], counts)
        self.assertEqual(result.suppressed_count, 1)

    def test_filtering_does_not_mutate_the_recorded_counts(self) -> None:
        counts, _ = baseline.parse_baseline_counts(
            baseline.build_baseline_payload([order_violation(10, 3)])
        )
        assert counts is not None
        before = dict(counts)
        baseline.filter_with_baseline([order_violation(10, 3)], counts)
        self.assertEqual(counts, before)


class ParseBaselineCountsTests(unittest.TestCase):
    @staticmethod
    def entry(**changes: object) -> dict[str, object]:
        base: dict[str, object] = {
            "path": "a.py",
            "rule": "CANON-01",
            "category": "",
            "message": "m",
            "count": 1,
        }
        return {**base, **changes}

    def parse(self, payload: object) -> str | None:
        return baseline.parse_baseline_counts(payload, "baseline.json")[1]

    def test_rejects_malformed_payloads_with_labelled_errors(self) -> None:
        self.assertIn("expected a JSON object", self.parse([]) or "")
        self.assertIn("expected 1, 2 or 3", self.parse({"version": 4}) or "")
        self.assertIn("Unsupported baseline version", self.parse({"version": True}) or "")
        self.assertIn("'entries' must be a list", self.parse({"version": 1}) or "")
        self.assertIn("expected an object", self.parse({"version": 1, "entries": [1]}) or "")

    def test_rejects_bad_entry_fields(self) -> None:
        for change in ({"count": 0}, {"count": True}, {"count": "1"}, {"path": 3}):
            payload = {"version": 1, "entries": [self.entry(**change)]}
            self.assertIsNotNone(self.parse(payload), change)

    def test_legacy_line_numbers_in_old_baselines_are_normalized_and_merged(self) -> None:
        payload = {
            "version": 1,
            "entries": [
                self.entry(message=ORDER.format(n=3), path="pkg\\a.py", count=1),
                self.entry(message=ORDER.format(n=9), path="pkg/a.py", count=2),
            ],
        }
        counts, error = baseline.parse_baseline_counts(payload)
        self.assertIsNone(error)
        assert counts is not None
        self.assertEqual(sum(counts.values()), 3)
        self.assertEqual(len(counts), 1)

    def test_roundtrip_through_json(self) -> None:
        payload = baseline.build_baseline_payload([order_violation(10, 3)])
        counts, error = baseline.parse_baseline_counts(json.loads(json.dumps(payload)))
        self.assertIsNone(error)
        self.assertEqual(sum((counts or {}).values()), 1)


if __name__ == "__main__":
    unittest.main()


class TwoPassMatchingTests(unittest.TestCase):
    def test_message_fallback_does_not_steal_a_symbol_match(self) -> None:
        old = Violation("a.py", 10, "LLM-02", "Empty catch block.", "empty-catch", symbol="f")
        new = Violation("a.py", 2, "LLM-02", "Empty catch block.", "empty-catch", symbol="g")
        counts, _ = baseline.parse_baseline_counts(baseline.build_baseline_payload([old]))
        result = baseline.filter_with_baseline([new, old], counts)
        self.assertEqual([item.symbol for item in result.remaining], ["g"])
        self.assertEqual(result.suppressed_count, 1)


class V1CompatibilityTests(unittest.TestCase):
    def test_v1_canon01_and_canon05_entries_match_split_categories(self) -> None:
        payload = {
            "version": 1,
            "entries": [
                {
                    "path": "a.py",
                    "rule": "CANON-01",
                    "category": "",
                    "message": "'helper' 92 lines (max 80) -> extract.",
                    "count": 1,
                },
                {
                    "path": "a.py",
                    "rule": "CANON-05",
                    "category": "nesting-depth",
                    "message": "'deep' nesting 5 (max 3)",
                    "count": 1,
                },
            ],
        }
        counts, error = baseline.parse_baseline_counts(payload)
        self.assertIsNone(error)
        current = [
            Violation("a.py", 3, "CANON-01", "'helper' 91 body lines (cap 80).", "fn-lines"),
            Violation("a.py", 9, "CANON-05", "'deep' depth 5 (cap 3)", "nesting-max"),
            Violation("a.py", 20, "CANON-01", "'other' 95 body lines (cap 80)", "fn-lines"),
        ]
        result = baseline.filter_with_baseline(current, counts)
        self.assertEqual(result.suppressed_count, 2)
        self.assertEqual(len(result.remaining), 1)
        self.assertIn("other", result.remaining[0].message)


def recorded_counts(violations: list[Violation]) -> baseline.BaselineCounts:
    counts, error = baseline.parse_baseline_counts(baseline.build_baseline_payload(violations))
    assert error is None and counts is not None
    return counts


def run_topdown(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


class GrownKeysTests(unittest.TestCase):
    def test_moved_file_is_not_growth(self) -> None:
        old_unit = Violation("a.py", 3, "LLM-03", "'run' is vague", "vague-name", symbol="run")
        moved = Violation("sub/a.py", 3, "LLM-03", "'run' is vague", "vague-name", symbol="run")
        old = recorded_counts([old_unit])
        self.assertEqual(baseline.grown_keys(old, baseline.count_violations([moved])), ())
        self.assertEqual(baseline.filter_with_baseline([moved], old).remaining, [])

    def test_move_does_not_hide_a_second_copy(self) -> None:
        old_unit = Violation("a.py", 3, "LLM-03", "'run' is vague", "vague-name", symbol="run")
        moved = Violation("sub/a.py", 3, "LLM-03", "'run' is vague", "vague-name", symbol="run")
        old = recorded_counts([old_unit])
        result = baseline.filter_with_baseline([moved, old_unit], old)
        self.assertEqual(result.suppressed_count, 1)
        self.assertEqual(len(result.remaining), 1)

    def test_grown_keys(self) -> None:
        recorded = [order_violation(10, 3)]
        old = recorded_counts(recorded)
        self.assertEqual(baseline.grown_keys(old, baseline.count_violations(recorded)), ())
        doubled = [order_violation(10, 3), order_violation(20, 3)]
        self.assertEqual(
            baseline.grown_keys(old, baseline.count_violations(doubled)),
            (baseline.baseline_key(recorded[0]),),
        )
        added = Violation("pkg/a.py", 4, "CANON-05", "'deep' depth 5 (cap 3)", "nesting-max")
        grown = baseline.grown_keys(old, baseline.count_violations([*recorded, added]))
        self.assertEqual(grown, (baseline.baseline_key(added),))

    def test_shrinking_is_never_growth(self) -> None:
        old = recorded_counts([order_violation(10, 3), order_violation(20, 3)])
        current = baseline.count_violations([order_violation(10, 3)])
        self.assertEqual(baseline.grown_keys(old, current), ())

    def test_renamed_message_under_same_symbol_is_not_growth(self) -> None:
        old = recorded_counts(
            [Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="A.f")]
        )
        renamed = Violation(
            "a.py", 40, "CANON-01", ORDER.format(n=9) + " more", "order", symbol="A.f"
        )
        self.assertEqual(baseline.grown_keys(old, baseline.count_violations([renamed])), ())

    def test_renamed_symbol_with_same_message_is_not_growth(self) -> None:
        old = recorded_counts(
            [Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="A.f")]
        )
        moved = Violation("a.py", 4, "CANON-01", ORDER.format(n=3), "order", symbol="A.g")
        self.assertEqual(baseline.grown_keys(old, baseline.count_violations([moved])), ())

    def test_v1_legacy_entries_absorb_split_rule_findings(self) -> None:
        payload = {
            "version": 1,
            "entries": [
                {
                    "path": "a.py",
                    "rule": "CANON-01",
                    "category": "",
                    "message": "'helper' 92 lines (max 80) -> extract.",
                    "count": 1,
                }
            ],
        }
        old, error = baseline.parse_baseline_counts(payload)
        assert error is None and old is not None
        renamed = Violation(
            "a.py", 3, "CANON-01", "'helper' 91 body lines (cap 80).", "fn-lines", symbol="helper"
        )
        self.assertEqual(baseline.grown_keys(old, baseline.count_violations([renamed])), ())

    def test_growth_message_names_the_first_grown_entry(self) -> None:
        key = baseline.baseline_key(Violation("pkg\\a.py", 3, "CANON-01", "x", "order", symbol="f"))
        self.assertEqual(
            baseline.growth_message((key,)),
            baseline.GROWTH_MESSAGE.format(
                count=1, path="pkg/a.py", rule="CANON-01", category="order", unit="f"
            ),
        )


class RatchetCliTests(unittest.TestCase):
    @staticmethod
    def make_repo(root: Path, source: str) -> Path:
        (root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
        src = root / "src"
        src.mkdir()
        (src / "order.py").write_text(source, encoding="utf-8")
        return src

    def test_write_refuses_growth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = self.make_repo(root, ORDER_ONE)
            baseline_file = root / "bl.json"
            first = run_topdown("--write-baseline", str(baseline_file), str(src))
            self.assertEqual(first.returncode, 0, msg=first.stderr)
            recorded = baseline_file.read_text(encoding="utf-8")
            (src / "order.py").write_text(ORDER_TWO, encoding="utf-8")
            refused = run_topdown("--write-baseline", str(baseline_file), str(src))
            self.assertEqual(refused.returncode, 2, msg=refused.stdout + refused.stderr)
            self.assertIn(
                baseline.GROWTH_MESSAGE.format(
                    count=1,
                    path="src/order.py",
                    rule="CANON-01",
                    category="order",
                    unit="caller_two",
                ),
                refused.stderr,
            )
            self.assertEqual(baseline_file.read_text(encoding="utf-8"), recorded)

    def test_accept_new_allows_growth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = self.make_repo(root, ORDER_ONE)
            baseline_file = root / "bl.json"
            run_topdown("--write-baseline", str(baseline_file), str(src))
            (src / "order.py").write_text(ORDER_TWO, encoding="utf-8")
            allowed = run_topdown("--write-baseline", str(baseline_file), "--accept-new", str(src))
            self.assertEqual(allowed.returncode, 0, msg=allowed.stderr)
            payload = json.loads(baseline_file.read_text(encoding="utf-8"))
            self.assertEqual(sum(entry["count"] for entry in payload["entries"]), 2)

    def test_accept_new_requires_write_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = self.make_repo(Path(tmp), ORDER_ONE)
            proc = run_topdown("--accept-new", str(src))
            self.assertEqual(proc.returncode, 2, msg=proc.stderr)
            self.assertIn(ACCEPT_NEW_NEEDS_WRITE, proc.stderr)


class InitBaselineTests(unittest.TestCase):
    def test_init_baseline_writes_the_ci_ratchet_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "order.py").write_text(ORDER_ONE, encoding="utf-8")
            proc = run_topdown("init", str(root), "--baseline")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertTrue((root / ".topdown-baseline.json").is_file())
            self.assertIn(CI_RATCHET_COMMAND, proc.stderr)
            self.assertIn(CI_RATCHET_NOTE, proc.stderr)


FN_LINES = "'{name}' is 200 body lines (cap 150). Aim for about 80, not 149."


def size_finding(symbol: str, legacy: str = "", path: str = "src/a.test.ts") -> Violation:
    message = FN_LINES.format(name=symbol)
    return Violation(path, 3, "CANON-01", message, "fn-lines", symbol=symbol, legacy_symbol=legacy)


def size_payload(version: int, symbol: str, count: int = 1, path: str = "src/a.test.ts") -> dict:
    entry = {
        "path": path,
        "rule": "CANON-01",
        "category": "fn-lines",
        "symbol": symbol,
        "message": FN_LINES.format(name=symbol),
        "count": count,
    }
    return {"version": version, "generated_by": "topdown", "entries": [entry]}


def counts_of(payload: dict) -> baseline.BaselineCounts:
    counts, error = baseline.parse_baseline_counts(payload, "baseline.json")
    assert counts is not None, error
    return counts


class VersionThreeUpgradeTests(unittest.TestCase):
    def test_upgrade_keeps_accepted_findings(self) -> None:
        counts = counts_of(size_payload(2, "<module>#2"))
        result = baseline.filter_with_baseline([size_finding("d / t", "<module>#2")], counts)
        self.assertEqual((result.remaining, result.suppressed_count), ([], 1))

    def test_new_finding_never_matches_old_key_in_v3_baseline(self) -> None:
        counts = counts_of(size_payload(3, "<module>#2"))
        result = baseline.filter_with_baseline([size_finding("d / t", "<module>#2")], counts)
        self.assertEqual((len(result.remaining), result.suppressed_count), (1, 0))

    def test_old_key_only_spends_budget_once(self) -> None:
        counts = counts_of(size_payload(2, "<module>#2"))
        findings = [size_finding("d / t", "<module>#2"), size_finding("d / u", "<module>#2")]
        result = baseline.filter_with_baseline(findings, counts)
        self.assertEqual((len(result.remaining), result.suppressed_count), (1, 1))

    def test_old_key_needs_same_path_rule_and_category(self) -> None:
        counts = counts_of(size_payload(2, "<module>#2"))
        other = size_finding("d / t", "<module>#2", path="src/b.test.ts")
        self.assertEqual(len(baseline.filter_with_baseline([other], counts).remaining), 1)

    def test_inserting_a_test_above_changes_nothing(self) -> None:
        written = baseline.build_baseline_payload([size_finding("d / t", "<module>#2")])
        self.assertEqual(written["version"], 3)
        counts = counts_of(written)
        moved_down = size_finding("d / t", "<module>#3")  # an old-numbering shift is irrelevant now
        self.assertEqual(baseline.filter_with_baseline([moved_down], counts).remaining, [])

    def test_unchanged_symbols_still_match_a_v2_baseline(self) -> None:
        counts = counts_of(size_payload(2, "helper"))
        self.assertEqual(
            baseline.filter_with_baseline([size_finding("helper")], counts).remaining, []
        )

    def test_moved_file_still_matches_a_v2_baseline(self) -> None:
        counts = counts_of(size_payload(2, "helper"))
        moved = size_finding("helper", path="src/elsewhere.test.ts")
        self.assertEqual(baseline.filter_with_baseline([moved], counts).remaining, [])

    def test_v2_module_entry_named_stale(self) -> None:
        counts = counts_of(size_payload(2, "<module>"))
        stale = baseline.stale_entries(counts, [size_finding("d / t", "<module>#2")])
        self.assertEqual(
            [key[3] for key in stale],
            [
                "v2:symbol:<module>"
                + baseline.IDENT_SEPARATOR
                + "message:"
                + FN_LINES.format(name="<module>")
            ],
        )

    def test_matched_v2_entry_is_not_stale(self) -> None:
        counts = counts_of(size_payload(2, "<module>#2"))
        self.assertEqual(baseline.stale_entries(counts, [size_finding("d / t", "<module>#2")]), [])

    def test_unsupported_version_message_lists_1_to_3(self) -> None:
        _, error = baseline.parse_baseline_counts({"version": 4, "entries": []}, "b.json")
        self.assertIn("expected 1, 2 or 3", error or "")

    def test_write_baseline_emits_version_3(self) -> None:
        self.assertEqual(baseline.build_baseline_payload([])["version"], 3)

    def test_version_bool_rejected(self) -> None:
        _, error = baseline.parse_baseline_counts({"version": True, "entries": []}, "b.json")
        self.assertIn("Unsupported baseline version", error or "")

    def test_growth_message_names_stale_entries(self) -> None:
        stale = baseline.stale_entries(counts_of(size_payload(2, "<module>")), [])
        grown = baseline.grown_keys_for({}, [size_finding("d / t")])
        text = baseline.growth_message(grown, stale)
        self.assertIn("1 version-2 <module> entries (first: src/a.test.ts)", text)

    def test_rewrite_over_v2_names_nothing_grown_when_legacy_matches(self) -> None:
        old = counts_of(size_payload(2, "<module>#2"))
        grown = baseline.grown_keys_for(old, [size_finding("d / t", "<module>#2")])
        self.assertEqual(grown, ())


def call_depth_violation(
    depth: int,
    *,
    symbol: str = "entry",
    path: str = "src/chain.py",
    tangled: bool = False,
) -> Violation:
    chain = " -> ".join(f"step_{index}" for index in range(depth + 1))
    message = (
        f"'{symbol}' has call chains too tangled to measure within the step budget "
        f"(depth unknown, at least {depth}) -> call these steps from '{symbol}' instead."
        if tangled
        else f"'{symbol}' reaches call depth {depth} ({chain}; max depth 4 in one file, "
        f"[entry] does not exempt depth) -> call these steps from '{symbol}' instead."
    )
    return Violation(path, 1, "CANON-01", message, "call-depth", symbol=symbol)


def chain_source(hops: int) -> str:
    lines = [
        f"def step_{index}() -> int:\n    value = step_{index + 1}()\n    return value + 1\n"
        for index in range(hops)
    ]
    lines.append(
        f"def step_{hops}() -> int:\n    a = 1\n    b = a + 1\n    c = b + 1\n    return c + 1\n"
    )
    return "\n".join(lines)


class CallDepthGrowthTests(unittest.TestCase):
    def test_same_depth_stays_suppressed(self) -> None:
        old = recorded_counts([call_depth_violation(4)])
        result = baseline.filter_with_baseline([call_depth_violation(4)], old)
        self.assertEqual((result.remaining, result.suppressed_count), ([], 1))

    def test_shorter_depth_stays_suppressed(self) -> None:
        old = recorded_counts([call_depth_violation(5)])
        for current in (call_depth_violation(4), call_depth_violation(3)):
            result = baseline.filter_with_baseline([current], old)
            self.assertEqual((result.remaining, result.suppressed_count), ([], 1))

    def test_deeper_chain_surfaces_instead_of_being_hidden(self) -> None:
        old = recorded_counts([call_depth_violation(4)])
        deeper = call_depth_violation(6)
        result = baseline.filter_with_baseline([deeper], old)
        self.assertEqual((result.remaining, result.suppressed_count), ([deeper], 0))
        self.assertEqual(baseline.grown_keys_for(old, [deeper]), (baseline.baseline_key(deeper),))

    def test_tangled_depth_growth_surfaces(self) -> None:
        old = recorded_counts([call_depth_violation(4)])
        tangled = call_depth_violation(5, tangled=True)
        result = baseline.filter_with_baseline([tangled], old)
        self.assertEqual((result.remaining, result.suppressed_count), ([tangled], 0))

    def test_legacy_or_empty_message_keeps_existing_suppression(self) -> None:
        for message in ("", "pre-existing call depth issue"):
            payload = {
                "version": 3,
                "generated_by": "topdown",
                "entries": [
                    {
                        "path": "src/chain.py",
                        "rule": "CANON-01",
                        "category": "call-depth",
                        "symbol": "entry",
                        "message": message,
                        "count": 1,
                    }
                ],
            }
            old = counts_of(payload)
            result = baseline.filter_with_baseline([call_depth_violation(6)], old)
            self.assertEqual((result.remaining, result.suppressed_count), ([], 1))

    def test_cli_blocks_baselined_call_depth_after_it_grows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
            src = root / "src"
            src.mkdir()
            target = src / "chain.py"
            target.write_text(chain_source(4), encoding="utf-8")
            baseline_file = root / "bl.json"

            write_proc = run_topdown("--write-baseline", str(baseline_file), str(src))
            self.assertEqual(write_proc.returncode, 0, msg=write_proc.stderr)
            same_proc = run_topdown("--baseline", str(baseline_file), str(src))
            self.assertEqual(same_proc.returncode, 0, msg=same_proc.stderr)

            target.write_text(chain_source(6), encoding="utf-8")
            grown_proc = run_topdown("--baseline", str(baseline_file), "--json", str(src))
            self.assertEqual(grown_proc.returncode, 1, msg=grown_proc.stderr + grown_proc.stdout)
            found = json.loads(grown_proc.stdout)["violations"]
            self.assertTrue(
                any(
                    item["category"] == "call-depth" and item["symbol"] == "step_2"
                    for item in found
                ),
                found,
            )
