"""The pure parts of scripts/mutate: snippet-must-occur-once, unittest output parsing, status."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

MUTATE_DIR = Path(__file__).resolve().parents[2] / "scripts" / "mutate"
sys.path.insert(0, str(MUTATE_DIR))

import mutate as runner  # noqa: E402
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


def _toml(ident: str) -> str:
    return (
        f'id = "{ident}"\n'
        'file = "topdown/a.py"\n'
        "original = 'x > 1'\n"
        "replacement = 'x >= 1'\n"
        'description = "off by one"\n'
        'tests = ["tests/unit/test_a.py"]\n'
    )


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
        mutants = core.parse_mutant_files([("one", _entry())])
        self.assertEqual(mutants[0].ident, "one")
        self.assertEqual(mutants[0].tests, ("tests/unit/test_a.py",))

    def test_file_name_must_equal_id(self) -> None:
        with self.assertRaisesRegex(ValueError, "must set id"):
            core.parse_mutant_files([("other", _entry())])

    def test_duplicate_ids_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate"):
            core.parse_mutant_files([("one", _entry()), ("one", _entry())])

    def test_results_are_sorted_by_id(self) -> None:
        files = [("b", _entry(id="b")), ("a", _entry(id="a"))]
        self.assertEqual([item.ident for item in core.parse_mutant_files(files)], ["a", "b"])

    def test_no_files_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "no mutant files"):
            core.parse_mutant_files([])

    def test_unchanged_replacement_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "differ"):
            core.parse_mutant_files([("one", _entry(replacement="x > 1"))])

    def test_missing_key_is_rejected(self) -> None:
        broken = _entry()
        del broken["tests"]
        with self.assertRaisesRegex(ValueError, "missing tests"):
            core.parse_mutant_files([("one", broken)])


class MutantDirectoryTests(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.directory = Path(holder.name)

    def _write(self, name: str, text: str) -> None:
        (self.directory / name).write_text(text, encoding="utf-8")

    def test_files_load_sorted_by_id(self) -> None:
        self._write("b.toml", _toml("b"))
        self._write("a.toml", _toml("a"))
        self.assertEqual([item.ident for item in runner.load_mutants(self.directory)], ["a", "b"])

    def test_file_named_for_another_id_is_rejected(self) -> None:
        self._write("a.toml", _toml("b"))
        with self.assertRaisesRegex(ValueError, "must set id"):
            runner.load_mutants(self.directory)

    def test_syntax_error_names_the_file(self) -> None:
        self._write("a.toml", "id = \n")
        with self.assertRaisesRegex(ValueError, "a.toml"):
            runner.load_mutants(self.directory)

    def test_shipped_directory_keeps_the_wave_9_mutants(self) -> None:
        self.assertGreaterEqual(len(runner.load_mutants()), 55)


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
