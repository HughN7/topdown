"""The pure parts of scripts/mutate: snippet-must-occur-once, unittest output parsing, status."""

from __future__ import annotations

import sys
import tomllib
import unittest
from pathlib import Path

MUTATE_DIR = Path(__file__).resolve().parents[2] / "scripts" / "mutate"
sys.path.insert(0, str(MUTATE_DIR))

import mutate_core as core  # noqa: E402

UNITTEST_OUTPUT = """\
.F.E
======================================================================
FAIL: test_a (tests.unit.test_x.Case.test_a) (i=1)
----------------------------------------------------------------------
======================================================================
FAIL: test_a (tests.unit.test_x.Case.test_a) (i=2)
----------------------------------------------------------------------
======================================================================
ERROR: test_b (tests.unit.test_y.Other.test_b)
----------------------------------------------------------------------
"""


def _entry(**changes: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": "one",
        "file": "topdown/a.py",
        "original": "x > 1",
        "replacement": "x >= 1",
        "description": "off by one",
        "tests": ["tests/unit/test_a.py"],
    }
    return {**entry, **changes}


class ApplySnippetTests(unittest.TestCase):
    def test_single_occurrence_is_replaced(self) -> None:
        self.assertEqual(core.apply_snippet("if x > 1:\n", "x > 1", "x >= 1"), "if x >= 1:\n")

    def test_missing_snippet_is_stale(self) -> None:
        self.assertIsNone(core.apply_snippet("if y:\n", "x > 1", "x >= 1"))

    def test_repeated_snippet_is_stale(self) -> None:
        self.assertIsNone(core.apply_snippet("x > 1\nx > 1\n", "x > 1", "x >= 1"))

    def test_empty_snippet_is_stale(self) -> None:
        self.assertIsNone(core.apply_snippet("anything", "", "x"))


class ParseFailuresTests(unittest.TestCase):
    def test_subtests_count_once_and_errors_are_kept(self) -> None:
        found = core.parse_failures(UNITTEST_OUTPUT)
        self.assertEqual(found, ("tests.unit.test_x.Case.test_a", "tests.unit.test_y.Other.test_b"))

    def test_clean_output_has_no_failures(self) -> None:
        self.assertEqual(core.parse_failures("...\nOK\n"), ())


class ClassifyRunTests(unittest.TestCase):
    def test_new_failure_kills(self) -> None:
        status, killers = core.classify_run(["t.a"], [], returncode=1, timed_out=False)
        self.assertEqual((status, killers), ("killed", ("t.a",)))

    def test_failure_already_in_baseline_does_not_kill(self) -> None:
        status, killers = core.classify_run(["t.a"], ["t.a"], returncode=1, timed_out=False)
        self.assertEqual((status, killers), ("survived", ()))

    def test_clean_run_survives(self) -> None:
        self.assertEqual(core.classify_run([], [], returncode=0, timed_out=False), ("survived", ()))

    def test_crash_without_named_tests_still_kills(self) -> None:
        status, killers = core.classify_run([], [], returncode=1, timed_out=False)
        self.assertEqual((status, killers), ("killed", (core.CRASH_KILLER,)))

    def test_timeout_is_its_own_status(self) -> None:
        status, killers = core.classify_run([], [], returncode=1, timed_out=True)
        self.assertEqual((status, killers), ("timeout", (core.TIMEOUT_KILLER,)))


class MutantTableTests(unittest.TestCase):
    def test_entry_is_parsed(self) -> None:
        mutants = core.parse_mutants({"mutant": [_entry()]})
        self.assertEqual(mutants[0].ident, "one")
        self.assertEqual(mutants[0].tests, ("tests/unit/test_a.py",))

    def test_duplicate_ids_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate"):
            core.parse_mutants({"mutant": [_entry(), _entry()]})

    def test_unchanged_replacement_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "differ"):
            core.parse_mutants({"mutant": [_entry(replacement="x > 1")]})

    def test_missing_key_is_rejected(self) -> None:
        broken = _entry()
        del broken["tests"]
        with self.assertRaisesRegex(ValueError, "missing tests"):
            core.parse_mutants({"mutant": [broken]})

    def test_shipped_table_parses_and_has_30_to_40_mutants(self) -> None:
        raw = tomllib.loads((MUTATE_DIR / "mutants.toml").read_text(encoding="utf-8"))
        self.assertTrue(30 <= len(core.parse_mutants(raw)) <= 40)


class ReportTests(unittest.TestCase):
    def test_json_rows_carry_count_and_sorted_killers(self) -> None:
        result = core.MutantResult("m", "killed", ("b", "a"))
        row = core.results_json([result])["mutants"][0]  # type: ignore[index]
        self.assertEqual(
            row, {"id": "m", "status": "killed", "killers": ["a", "b"], "killer_count": 2}
        )

    def test_require_killers_threshold(self) -> None:
        thin = core.MutantResult("m", "killed", ("a",))
        self.assertTrue(core.below_required(thin, 2))
        self.assertFalse(core.below_required(thin, 1))

    def test_stale_always_below_required(self) -> None:
        self.assertTrue(core.below_required(core.MutantResult("m", "stale", ()), 1))

    def test_path_spec_and_dotted_module(self) -> None:
        self.assertTrue(core.is_path_spec("tests/unit/test_*.py"))
        self.assertFalse(core.is_path_spec("tests.unit.test_a"))
        self.assertEqual(core.dotted_module("tests/unit/test_a.py"), "tests.unit.test_a")


if __name__ == "__main__":
    unittest.main()
