"""Cognitive complexity (CANON-05/complexity): Sonar-style counting across language families."""

# ruff: noqa: E501

from __future__ import annotations

import dataclasses
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import canon05_complexity
from topdown.core.rules.canon05_flow import measure_file_functions, measure_function_complexity
from topdown.core.rules.registry import evaluate_parsed_file

# A method of a class declared inside `outer`: `go` scores 6 (for 1, if 2, if 3); `outer` scores 0.
LOCAL_METHOD_SOURCE = (
    "def outer(items, flag):\n"
    "    class Worker:\n"
    "        def go(self, rows):\n"
    "            for row in rows:\n"
    "                if row:\n"
    "                    if flag:\n"
    "                        return 1\n"
    "            return 0\n"
    "    return Worker().go(items)\n"
)

ARM_COUNT = 30

# One nested case per language: if (+1) > loop (+2) > if (+3) = 6
NESTED_CASES = {
    "mod.py": "def f(xs, a):\n    if a:\n        for item in xs:\n            if item:\n                pass\n",
    "mod.ts": "function f(xs, a) { if (a) { for (const item of xs) { if (item) { run(); } } } }\n",
    "mod.tsx": "function f(xs, a) { if (a) { for (const item of xs) { if (item) { run(); } } } }\n",
    "mod.js": "function f(xs, a) { if (a) { for (const item of xs) { if (item) { run(); } } } }\n",
    "mod.rs": "fn f(xs: Vec<i32>, a: bool) { if a { for item in xs { if item > 0 { run(); } } } }\n",
    "Mod.swift": "func f(xs: [Int], a: Bool) {\n if a {\n for item in xs {\n if item > 0 { run() }\n }\n }\n}\n",
    "mod.go": "package m\nfunc f(xs []int, a bool) {\n if a {\n for _, item := range xs {\n if item > 0 { run() }\n }\n }\n}\n",
    "mod.c": "void f(int *xs, int a) { if (a) { for (int i = 0; i < 3; i++) { if (xs[i]) { run(); } } } }\n",
    "mod.zig": "fn f(xs: []u8, a: bool) void { if (a) { for (xs) |item| { if (item > 0) { run(); } } } }\n",
    "Panel.svelte": '<script lang="ts">\n  export function f(xs, a) { if (a) { for (const item of xs) { if (item) { run(); } } } }\n</script>\n',
}


def _arms(template: str) -> str:
    return "".join(template.format(number=number) for number in range(ARM_COUNT))


FLAT_SWITCH_CASES = {
    "mod.py": "def f(x):\n    match x:\n" + _arms("        case {number}:\n            pass\n"),
    "mod.ts": "function f(x) { switch (x) { " + _arms("case {number}: run(); break; ") + "} }\n",
    "mod.rs": "fn f(x: i32) { match x { " + _arms("{number} => run(), ") + "_ => {} } }\n",
    "Mod.swift": "func f(x: Int) {\n switch x {\n"
    + _arms("case {number}: run()\n")
    + "default: break\n }\n}\n",
    "mod.go": "package m\nfunc f(x int) {\n switch x {\n"
    + _arms("case {number}:\n run()\n")
    + "}\n}\n",
    "mod.c": "void f(int x) { switch (x) { " + _arms("case {number}: run(); break; ") + "} }\n",
    "mod.zig": "fn f(x: u8) void { switch (x) { "
    + _arms("{number} => run(), ")
    + "else => {} } }\n",
}


def _measure(source: str, path: str, name: str = "f") -> int:
    parsed = build_parsed_file(source, path, "/repo/" + path)
    assert not parsed.parse_errors, (path, parsed.parse_errors)
    for block in parsed.blocks:
        for entry in (*block.top_functions, *block.member_functions):
            if entry.name == name:
                return measure_function_complexity(entry.node, block.source_bytes, block.spec)[0]
    raise AssertionError(f"no function {name} in {path}")


class CognitiveComplexityTests(unittest.TestCase):
    def test_flat_switch_with_many_arms_is_at_most_three(self) -> None:
        for path, source in FLAT_SWITCH_CASES.items():
            with self.subTest(path=path):
                self.assertLessEqual(_measure(source, path), 3)
                self.assertGreaterEqual(_measure(source, path), 1)

    def test_nested_if_in_loop_in_if_scores_nesting_increments_per_language(self) -> None:
        for path, source in NESTED_CASES.items():
            with self.subTest(path=path):
                self.assertEqual(_measure(source, path), 6)

    def test_boolean_operator_sequences_count_one_per_run(self) -> None:
        self.assertEqual(_measure("def f(a, b, c):\n    return a and b and c\n", "m.py"), 1)
        self.assertEqual(_measure("def f(a, b, c):\n    return a and b or c\n", "m.py"), 2)
        ts_chain = "function f(a, b, c, d) { return a && b || c && d; }\n"
        self.assertEqual(_measure(ts_chain, "m.ts"), 3)
        self.assertEqual(_measure("fn f(a: bool, b: bool) -> bool { a && b }\n", "m.rs"), 1)
        zig_runs = "fn f(a: bool, b: bool, c: bool) bool { return a and b or c; }\n"
        self.assertEqual(_measure(zig_runs, "m.zig"), 2)

    def test_else_if_and_else_cost_one_flat_and_open_a_nesting_level(self) -> None:
        source = (
            "def f(a, b):\n    if a:\n        pass\n    elif b:\n        pass\n"
            "    else:\n        if a:\n            pass\n"
        )
        # if 1, elif 1, else 1, nested if inside else 1 + nesting 1
        self.assertEqual(_measure(source, "m.py"), 5)

    def test_catch_ternary_and_labeled_jump_count(self) -> None:
        self.assertEqual(
            _measure("def f(a):\n    try:\n        pass\n    except E:\n        pass\n", "m.py"), 1
        )
        self.assertEqual(_measure("def f(a):\n    return 1 if a else 2\n", "m.py"), 1)
        labeled = "function f(xs) { outer: for (const x of xs) { break outer; } }\n"
        self.assertEqual(_measure(labeled, "m.ts"), 2)
        self.assertEqual(_measure("function f(xs) { for (const x of xs) { break; } }\n", "m.ts"), 1)
        self.assertEqual(_measure("void f(int x) { goto done; done: return; }\n", "m.c"), 1)

    def test_recursion_is_not_counted(self) -> None:
        self.assertEqual(_measure("def f(n):\n    return f(n - 1)\n", "m.py"), 0)

    def test_closure_deepens_nesting_without_cost(self) -> None:
        source = (
            "function f(xs, a) { if (a) { xs.forEach((item) => { if (item) { run(); } }); } }\n"
        )
        self.assertEqual(_measure(source, "m.ts"), 4)

    def test_swift_do_block_is_not_a_branch_but_repeat_is_a_loop(self) -> None:
        self.assertEqual(_measure("func f() {\n do { run() }\n}\n", "Mod.swift"), 0)
        self.assertEqual(
            _measure("func f() {\n do { try run() } catch { fix() }\n}\n", "Mod.swift"), 1
        )
        self.assertEqual(
            _measure("func f(a: Bool) {\n repeat { run() } while a\n}\n", "Mod.swift"), 1
        )

    def test_c_switch_counts_once_whatever_the_case_arms(self) -> None:
        source = "void f(int x) { switch (x) { case 1: case 2: run(); break; default: stop(); } }\n"
        self.assertEqual(_measure(source, "m.c"), 1)

    def test_result_builder_trailing_closure_adds_no_nesting(self) -> None:
        # A SwiftUI body: the VStack closure is a trailing closure in a result-builder scope, so the
        # if inside it is not a level deeper. if (+1) > if (+2) = 3.
        source = (
            "struct Follow: View {\n var body: some View {\n  VStack {\n"
            "   if a {\n    if b { run() }\n   }\n  }\n }\n}\n"
        )
        self.assertEqual(_measure(source, "Follow.swift", name="body"), 3)

    def test_swiftui_body_ifs_still_score_their_nesting(self) -> None:
        # Branches directly in a body still nest: if (+1) > if (+2) > if (+3) = 6. The same closure in
        # a plain function still nests: if (+2) > if (+3) = 5.
        body = (
            "struct Follow: View {\n var body: some View {\n  if a {\n   if b {\n"
            "    if c { run() }\n   }\n  }\n }\n}\n"
        )
        plain = "func f(a: Bool, b: Bool) {\n VStack {\n  if a {\n   if b { run() }\n  }\n }\n}\n"
        self.assertEqual(_measure(body, "Follow.swift", name="body"), 6)
        self.assertEqual(_measure(plain, "Mod.swift"), 5)

    def test_nested_function_is_measured_apart(self) -> None:
        source = "def f(a):\n    def inner(b):\n        if b:\n            pass\n    return a\n"
        self.assertEqual(_measure(source, "m.py"), 0)

    def test_method_of_class_declared_in_a_function_is_measured_on_its_own(self) -> None:
        parsed = build_parsed_file(LOCAL_METHOD_SOURCE, "m.py", "/repo/m.py")
        rows = measure_file_functions(parsed)
        self.assertEqual(sorted((row.name, row.cc) for row in rows), [("go", 6), ("outer", 0)])

    def test_complexity_rule_reports_a_method_of_a_class_declared_in_a_function(self) -> None:
        parsed = build_parsed_file(LOCAL_METHOD_SOURCE, "m.py", "/repo/m.py")
        defaults = TopdownConfig()
        strict = dataclasses.replace(
            defaults, thresholds=dataclasses.replace(defaults.thresholds, max_complexity=5)
        )
        found = evaluate_parsed_file(
            parsed, strict, block_rules=canon05_complexity.BLOCK_RULES, file_rules=()
        )
        self.assertEqual([(entry.line, entry.category) for entry in found], [(3, "complexity")])
        self.assertEqual(
            found[0].message, canon05_complexity.COMPLEXITY_MESSAGE.format(name="go", cc=6, limit=5)
        )

    def test_swift_guard_costs_nothing(self) -> None:
        # Early exits are the preferred style, so `guard` adds no cognitive complexity at all.
        source = (
            "func f(a: Int?, b: Int?, c: Int?) -> Int {\n"
            " guard let x = a else { return 0 }\n"
            " guard let y = b else { return 1 }\n"
            " guard let z = c else { return 2 }\n"
            " return x + y + z\n}\n"
        )
        self.assertEqual(_measure(source, "Mod.swift"), 0)


if __name__ == "__main__":
    unittest.main()
