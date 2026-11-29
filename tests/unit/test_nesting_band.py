"""CANON-05 nesting band: depth 3 warns (nesting-depth), depth 4+ blocks (nesting-max)."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules import canon05_flow
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()


def run(source: str, path: str) -> list[Violation]:
    parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)
    return list(
        evaluate_parsed_file(parsed, DEFAULT, block_rules=canon05_flow.BLOCK_RULES, file_rules=())
    )


def nesting(found: list[Violation]) -> list[tuple[str, str]]:
    return [
        (entry.category or "", entry.level)
        for entry in found
        if entry.rule == "CANON-05" and (entry.category or "").startswith("nesting")
    ]


class NestingBandTests(unittest.TestCase):
    def test_depth3_warns(self) -> None:
        found = run(
            """
            def f(a, b, c):
                if a:
                    if b:
                        if c:
                            return 1
                return 0
            """,
            "pkg/mod.py",
        )
        self.assertEqual(nesting(found), [("nesting-depth", "warn")])
        self.assertIn("has nesting depth 3 (target 2). Try in order:", found[0].message)

    def test_depth4_blocks(self) -> None:
        found = run(
            """
            def f(a, b, c, d):
                if a:
                    if b:
                        if c:
                            if d:
                                return 1
                return 0
            """,
            "pkg/mod.py",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("has nesting depth 4 (cap 3). Try in order:", found[0].message)

    def test_else_if_flat(self) -> None:
        found = run(
            """
            def f(items):
                for item in items:
                    if item == 1:
                        return 1
                    elif item == 2:
                        return 2
                    elif item == 3:
                        return 3
                return 0
            """,
            "pkg/mod.py",
        )
        self.assertEqual(nesting(found), [])

    def test_gpui_when_closure_no_depth(self) -> None:
        found = run(
            """
            fn render(&mut self) {
                if a {
                    div().when(b, |d| { if c { d } else { d } })
                }
            }
            """,
            "src/view.rs",
        )
        self.assertEqual(nesting(found), [])

    def test_swiftui_viewbuilder_func_depth4_exclusion(self) -> None:
        builder = """
            struct Screen {
                @ViewBuilder
                func content(a: Bool, b: Bool, c: Bool, d: Bool) -> some View {
                    if a {
                        if b {
                            switch c {
                            case true:
                                if d {
                                    Text("x")
                                }
                            default:
                                EmptyView()
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@ViewBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-max", "block")])

    def test_swiftui_viewbuilder_function_ifs_are_flat(self) -> None:
        builder = """
            struct Screen {
                @ViewBuilder
                func content(a: Bool, b: Bool, c: Bool) -> some View {
                    if a {
                        if b {
                            if c {
                                Text("x")
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@ViewBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-depth", "warn")])

    def test_swift_result_builder_attr_flattens_depth(self) -> None:
        builder = """
            struct Screen {
                @resultBuilder
                func content(a: Bool, b: Bool, c: Bool) -> some View {
                    if a {
                        if b {
                            if c {
                                Text("x")
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@resultBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-depth", "warn")])

    def test_swiftui_body_if_switch_flat(self) -> None:
        body = """
            struct Screen: View {
                var body: some View {
                    if a {
                        if b {
                            switch c {
                            case true:
                                if d {
                                    Text("x")
                                }
                            default:
                                EmptyView()
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(body, "Sources/Screen.swift")), [])
        plain = body.replace("var body: some View", "var body: Int")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-max", "block")])

    def test_swiftui_scene_body_if_switch_flat(self) -> None:
        body = """
            struct App: App {
                var body: some Scene {
                    if a {
                        if b {
                            switch c {
                            case true:
                                if d {
                                    WindowGroup {}
                                }
                            default:
                                EmptyView()
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(body, "Sources/App.swift")), [])
        plain = body.replace("var body: some Scene", "var body: Int")
        self.assertEqual(nesting(run(plain, "Sources/App.swift")), [("nesting-max", "block")])

    def test_swiftui_viewbuilder_computed_property_flat(self) -> None:
        builder = """
            struct Screen {
                @ViewBuilder
                var content: some View {
                    if a {
                        if b {
                            if c {
                                if d { Text("x") }
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@ViewBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-max", "block")])

    def test_plain_computed_property_depth4_blocks(self) -> None:
        found = run(
            """
            struct Screen {
                var total: Int {
                    if a {
                        if b {
                            if c {
                                if d { return 1 }
                            }
                        }
                    }
                    return 0
                }
            }
            """,
            "Sources/Screen.swift",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("'total' has nesting depth 4 (cap 3).", found[0].message)

    def test_swift_subscript_has_no_nested_fn(self) -> None:
        found = run(
            """
            struct Grid {
                subscript(i: Int) -> Int {
                    if i > 0 {
                        return 1
                    }
                    return 0
                }
            }
            """,
            "Sources/Grid.swift",
        )
        self.assertEqual([entry for entry in found if entry.category == "nested-fn"], [])

    def test_module_level_nesting_blocks(self) -> None:
        found = run(
            """
            if a:
                if b:
                    if c:
                        if d:
                            print(1)
            """,
            "pkg/script.py",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("'<module>' has nesting depth 4 (cap 3).", found[0].message)

    def test_method_of_class_declared_in_a_function_is_its_own_unit(self) -> None:
        # `go` is a method of a class that sits inside `outer`. Its body nests four levels deep, so
        # it is measured as a function of its own: one finding, at `go`, and none at `outer`.
        found = run(
            """
            def outer(items, flag):
                class Worker:
                    def go(self, rows):
                        for row in rows:
                            if row:
                                if flag:
                                    if items:
                                        return 1
                        return 0
                return Worker().go(items)
            """,
            "pkg/local.py",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertEqual(found[0].line, 3)
        self.assertIn("'go' has nesting depth 4 (cap 3).", found[0].message)


if __name__ == "__main__":
    unittest.main()
