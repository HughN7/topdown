"""CANON-05/complex-comprehension: Python comprehension clauses, and iterator adapter chains in
Rust, TypeScript, JavaScript and Swift. Go, C and Zig have neither construct, so they never fire."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_table import ROWS_BY_KEY

CATEGORY = "complex-comprehension"
RUST_CHAIN_FIVE_LINES = (
    "pub fn total(xs: &[i32]) -> i32 {\n"
    "    xs.iter()\n"
    "        .map(|x| x + 1)\n"
    "        .filter(|x| *x > 0)\n"
    "        .map(|x| x * 2)\n"
    "        .filter(|x| *x < 9)\n"
    "        .fold(0, |a, b| a + b)\n"
    "}\n"
)


def _flagged_lines(source: str, path: str) -> list[int]:
    found = check_source(source, path)
    return sorted(
        entry.line for entry in found if entry.rule == "CANON-05" and entry.category == CATEGORY
    )


class PythonComprehensionTests(unittest.TestCase):
    def test_nested_comprehension_with_two_fors_reports_once_per_line(self) -> None:
        source = "def f(rows):\n    return [c for c in (x for r in rows for x in r)]\n"
        self.assertEqual(_flagged_lines(source, "m.py"), [2])

    def test_two_for_clauses_flag(self) -> None:
        source = "def pick(rows):\n    return [cell for row in rows for cell in row]\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [2])

    def test_two_if_clauses_flag(self) -> None:
        source = "def pick(rows):\n    return [row for row in rows if row if len(row) > 1]\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [2])

    def test_dict_comprehension_with_two_for_clauses_flags(self) -> None:
        source = "def index(rows):\n    return {row[0]: cell for row in rows for cell in row}\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [2])

    def test_set_comprehension_with_two_if_clauses_flags(self) -> None:
        source = "def unique(rows):\n    return {row for row in rows if row if row > 0}\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [2])

    def test_generator_argument_with_two_for_clauses_flags(self) -> None:
        source = "def total(rows):\n    return sum(cell for row in rows for cell in row)\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [2])

    def test_nested_comprehension_flags_the_outer_one_once(self) -> None:
        source = "def grid(rows):\n    return [[cell for cell in row] for row in rows]\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [2])

    def test_one_for_and_one_if_is_simple(self) -> None:
        source = "def pick(rows):\n    return [row for row in rows if row]\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [])

    def test_plain_generator_is_simple(self) -> None:
        source = "def total(rows):\n    return sum(row for row in rows)\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [])

    def test_ternary_in_the_body_is_not_an_if_clause(self) -> None:
        source = "def pick(rows):\n    return [row if row else None for row in rows]\n"
        self.assertEqual(_flagged_lines(source, "mod.py"), [])

    def test_test_files_are_not_exempt(self) -> None:
        source = "def pick(rows):\n    return [cell for row in rows for cell in row]\n"
        self.assertEqual(_flagged_lines(source, "test_pick.py"), [2])


class RustChainTests(unittest.TestCase):
    def test_five_adapters_in_one_chain_flag(self) -> None:
        self.assertEqual(_flagged_lines(RUST_CHAIN_FIVE_LINES, "mod.rs"), [2])

    def test_four_adapters_are_simple(self) -> None:
        source = (
            "pub fn total(xs: &[i32]) -> i32 {\n"
            "    xs.iter().map(|x| x + 1).filter(|x| *x > 0).map(|x| x * 2).fold(0, |a, b| a + b)\n"
            "}\n"
        )
        self.assertEqual(_flagged_lines(source, "mod.rs"), [])

    def test_named_intermediate_steps_are_simple(self) -> None:
        source = (
            "pub fn total(xs: &[i32]) -> i32 {\n"
            "    let doubled: Vec<i32> = xs.iter().map(|x| x * 2).collect();\n"
            "    let kept: Vec<i32> = doubled.iter().filter(|x| **x > 0).copied().collect();\n"
            "    kept.iter().fold(0, |a, b| a + b)\n"
            "}\n"
        )
        self.assertEqual(_flagged_lines(source, "mod.rs"), [])

    def test_a_long_chain_is_reported_once(self) -> None:
        source = (
            "pub fn total(xs: &[i32]) -> i32 {\n"
            "    xs.iter().map(|x| x + 1).filter(|x| *x > 0).map(|x| x * 2)"
            ".filter(|x| *x < 9).enumerate().skip(1).fold(0, |a, b| a + b)\n"
            "}\n"
        )
        self.assertEqual(_flagged_lines(source, "mod.rs"), [2])

    def test_a_chain_nested_in_a_closure_counts_on_its_own(self) -> None:
        source = (
            "pub fn total(rows: &[Vec<i32>]) -> i32 {\n"
            "    rows.iter().map(|row| row.iter().map(|x| x + 1).filter(|x| *x > 0)"
            ".map(|x| x * 2).filter(|x| *x < 9).fold(0, |a, b| a + b)).sum()\n"
            "}\n"
        )
        self.assertEqual(_flagged_lines(source, "mod.rs"), [2])


class TypeScriptChainTests(unittest.TestCase):
    def test_typescript_five_adapters_flag(self) -> None:
        source = "export const total = xs.map(f).filter(g).map(h).filter(k).reduce(m, 0);\n"
        self.assertEqual(_flagged_lines(source, "mod.ts"), [1])

    def test_tsx_five_adapters_flag(self) -> None:
        source = "export const total = xs.map(f).filter(g).map(h).filter(k).reduce(m, 0);\n"
        self.assertEqual(_flagged_lines(source, "mod.tsx"), [1])

    def test_typescript_two_adapters_are_simple(self) -> None:
        source = "export const doubled = xs.map(f).filter(g);\n"
        self.assertEqual(_flagged_lines(source, "mod.ts"), [])


class JavaScriptChainTests(unittest.TestCase):
    def test_javascript_five_adapters_with_flatmap_flag(self) -> None:
        source = "export const total = xs.map(f).filter(g).flatMap(h).filter(k).reduce(m, 0);\n"
        self.assertEqual(_flagged_lines(source, "mod.js"), [1])

    def test_javascript_single_filter_is_simple(self) -> None:
        source = "export const shown = items.filter(keep);\n"
        self.assertEqual(_flagged_lines(source, "mod.js"), [])


class SwiftChainTests(unittest.TestCase):
    def test_five_adapters_with_compact_map_flag(self) -> None:
        source = (
            "func total(_ xs: [Int]) -> Int {\n"
            "    return xs.map { $0 + 1 }.filter { $0 > 0 }.map { $0 * 2 }"
            ".compactMap { $0 }.reduce(0, +)\n"
            "}\n"
        )
        self.assertEqual(_flagged_lines(source, "mod.swift"), [2])

    def test_enumerated_counts_as_an_adapter(self) -> None:
        source = (
            "func pairs(_ xs: [Int]) -> Int {\n"
            "    return xs.enumerated().map { $0 }.filter { $0.0 > 0 }.map { $0.1 }"
            ".compactMap { $0 }.reduce(0, +)\n"
            "}\n"
        )
        self.assertEqual(_flagged_lines(source, "mod.swift"), [2])

    def test_one_filter_is_simple(self) -> None:
        source = "func positives(_ xs: [Int]) -> [Int] {\n    return xs.filter { $0 > 0 }\n}\n"
        self.assertEqual(_flagged_lines(source, "mod.swift"), [])


class NoDetectorLanguageTests(unittest.TestCase):
    def test_go_c_and_zig_never_fire_on_loops(self) -> None:
        cases = {
            "mod.go": (
                "package mod\n\nfunc total(xs []int) int {\n\tsum := 0\n"
                "\tfor _, x := range xs {\n\t\tsum += x\n\t}\n\treturn sum\n}\n"
            ),
            "mod.c": (
                "int total(int xs[], int count) {\n    int sum = 0;\n"
                "    for (int index = 0; index < count; index++) {\n"
                "        sum += xs[index];\n    }\n    return sum;\n}\n"
            ),
            "mod.zig": (
                "pub fn total(xs: []const i32) i32 {\n    var sum: i32 = 0;\n"
                "    for (xs) |x| {\n        sum += x;\n    }\n    return sum;\n}\n"
            ),
        }
        for path, source in cases.items():
            with self.subTest(path=path):
                self.assertEqual(_flagged_lines(source, path), [])


class RowTests(unittest.TestCase):
    def test_row_is_checked_warn_for_the_detector_languages(self) -> None:
        row = ROWS_BY_KEY["CANON-05/complex-comprehension"]
        self.assertEqual(row.default_level, "warn")
        self.assertEqual(row.label, "checked")
        self.assertEqual(
            set(row.languages),
            {"python", "typescript", "tsx", "javascript", "rust", "swift"},
        )

    def test_flagged_entries_are_warn_level(self) -> None:
        source = "def pick(rows):\n    return [cell for row in rows for cell in row]\n"
        found = [entry for entry in check_source(source, "mod.py") if entry.category == CATEGORY]
        self.assertEqual([entry.level for entry in found], ["warn"])
        self.assertEqual(
            found[0].message,
            "complex comprehension: split into a named loop or named intermediate steps",
        )


if __name__ == "__main__":
    unittest.main()
