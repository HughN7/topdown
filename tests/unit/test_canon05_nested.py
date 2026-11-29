"""CANON-05 nested-fn and nested-ternary: named nested declarations only, never from parse-error
regions, and the C GNU `?:` fallback operator is not a ternary."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules import canon05_flow
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.core.ts_node import TreeSitterNode

DEFAULT = TopdownConfig()


def run(source: str, path: str) -> list[Violation]:
    parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)
    return list(
        evaluate_parsed_file(parsed, DEFAULT, block_rules=canon05_flow.BLOCK_RULES, file_rules=())
    )


def lines_of(found: list[Violation], category: str) -> list[int]:
    return sorted(
        entry.line for entry in found if entry.rule == "CANON-05" and entry.category == category
    )


def types_under_errors(root: TreeSitterNode) -> list[str]:
    """Node types that sit beneath an ERROR node (fixture sanity check, not rule logic)."""
    found: list[str] = []
    stack: list[tuple[TreeSitterNode, bool]] = [(root, False)]
    while stack:
        node, in_error = stack.pop()
        if in_error:
            found.append(node.type)
        stack.extend((child, in_error or node.type == "ERROR") for child in node.named_children)
    return found


def error_conditionals_without_consequence(root: TreeSitterNode) -> list[int]:
    """Lines of conditional expressions that have a parse error inside and no consequence field
    (fixture sanity check, not rule logic)."""
    found: list[int] = []
    stack: list[TreeSitterNode] = [root]
    while stack:
        node = stack.pop()
        if (
            node.type == "conditional_expression"
            and node.has_error
            and node.child_by_field_name("consequence") is None
        ):
            found.append(node.start_point[0] + 1)
        stack.extend(node.named_children)
    return found


class NestedFnTests(unittest.TestCase):
    def test_named_nested_declarations_are_flagged(self) -> None:
        cases = [
            (
                "mod.py",
                """
                def outer(count):
                    def inner(step):
                        return step + 1
                    return inner(count)
                """,
                [2],
            ),
            (
                "mod.rs",
                """
                fn outer(count: i64) -> i64 {
                    fn inner(step: i64) -> i64 {
                        step + 1
                    }
                    inner(count)
                }
                """,
                [2],
            ),
            (
                "Mod.swift",
                """
                func outer(count: Int) -> Int {
                    func inner(step: Int) -> Int {
                        return step + 1
                    }
                    return inner(count)
                }
                """,
                [2],
            ),
            (
                "mod.js",
                """
                function outer(count) {
                  function inner(step) {
                    return step + 1;
                  }
                  return inner(count);
                }
                """,
                [2],
            ),
        ]
        for path, source, expected in cases:
            with self.subTest(path=path):
                self.assertEqual(lines_of(run(source, path), "nested-fn"), expected)

    def test_c_macro_loop_header_and_gnu_nested_function_are_not_flagged(self) -> None:
        # nested-fn is off for C (roles/nesting.py): a macro loop header with a block body parses as
        # a nested function_definition, and the GNU nested function is too rare to police.
        cases = [
            """
            void count(int cpus) {
                for_each_possible_cpu(cpu) {
                    run(cpu);
                }
            }
            """,
            """
            int outer(int count) {
                int inner(int step) {
                    return step + 1;
                }
                return inner(count);
            }
            """,
        ]
        for index, source in enumerate(cases):
            with self.subTest(case=index):
                self.assertEqual(lines_of(run(source, "mod.c"), "nested-fn"), [])

    def test_nested_declarations_in_typescript_and_python_stay_flagged(self) -> None:
        ts = (
            "function outer(count) {\n  function inner(step) {\n    return step + 1;\n  }\n"
            "  return inner(count);\n}\n"
        )
        py = (
            "def outer(count):\n    def inner(step):\n"
            "        return step + 1\n    return inner(count)\n"
        )
        self.assertEqual(lines_of(run(ts, "mod.ts"), "nested-fn"), [2])
        self.assertEqual(lines_of(run(py, "mod.py"), "nested-fn"), [2])

    def test_closures_and_lambdas_are_not_nested_functions(self) -> None:
        cases = [
            (
                "mod.rs",
                """
                fn outer(count: i64) -> i64 {
                    let add_one = |value: i64| value + 1;
                    add_one(count)
                }
                """,
            ),
            (
                "Mod.swift",
                """
                func outer(count: Int) -> Int {
                    let addOne = { value in value + 1 }
                    return addOne(count)
                }
                """,
            ),
            (
                "mod.js",
                """
                function outer(count) {
                  const addOne = (value) => value + 1;
                  return addOne(count);
                }
                """,
            ),
            (
                "mod.py",
                """
                def outer(count):
                    add_one = lambda value: value + 1
                    return add_one(count)
                """,
            ),
            (
                "mod.js",
                """
                function outer(count) {
                  const counter = function* () { yield count; };
                  return counter();
                }
                """,
            ),
        ]
        for index, (path, source) in enumerate(cases):
            with self.subTest(case=index, path=path):
                self.assertEqual(lines_of(run(source, path), "nested-fn"), [])

    def test_named_declaration_inside_a_closure_still_counts(self) -> None:
        source = """
            fn outer(count: i64) -> i64 {
                let run = || {
                    fn inner(step: i64) -> i64 {
                        step + 1
                    }
                    inner(count)
                };
                run()
            }
            """
        self.assertEqual(lines_of(run(source, "mod.rs"), "nested-fn"), [3])

    def test_methods_of_types_declared_inside_a_function_are_not_nested_functions(self) -> None:
        cases = [
            (
                "mod.rs",
                """
                fn outer() -> i64 {
                    struct Tally;
                    impl Tally {
                        fn total(&self) -> i64 {
                            1
                        }
                    }
                    Tally.total()
                }
                """,
            ),
            (
                "Mod.swift",
                """
                func outer() -> Int {
                    class Listener {
                        init() {}
                        func poll() -> Int {
                            return 1
                        }
                        var ready: Int {
                            return 2
                        }
                    }
                    return Listener().poll()
                }
                """,
            ),
            (
                "mod.py",
                """
                def outer():
                    class Box:
                        def total(self):
                            return 1
                    return Box().total()
                """,
            ),
            (
                "mod.js",
                """
                function outer() {
                  class Box {
                    total() { return 1; }
                  }
                  return new Box().total();
                }
                """,
            ),
            (
                "mod.zig",
                """
                fn outer() i32 {
                    const Helper = struct {
                        fn value() i32 {
                            return 1;
                        }
                    };
                    return Helper.value();
                }
                """,
            ),
        ]
        for index, (path, source) in enumerate(cases):
            with self.subTest(case=index, path=path):
                self.assertEqual(lines_of(run(source, path), "nested-fn"), [])

    def test_named_declarations_inside_methods_of_local_types_are_flagged(self) -> None:
        # The method itself belongs to its type and is not flagged; a named declaration inside
        # the method body is nested in a function and is flagged.
        cases = [
            (
                "mod.py",
                """
                def outer(count):
                    class Box:
                        def total(self):
                            def helper(step):
                                return step + 1
                            return helper(count)
                    return Box().total()
                """,
                [4],
            ),
            (
                "mod.py",
                """
                def outer(count):
                    class Box:
                        def total(self):
                            class Inner:
                                def value(self):
                                    def helper():
                                        return count
                                    return helper()
                            return Inner().value()
                    return Box().total()
                """,
                [6],
            ),
            (
                "mod.rs",
                """
                fn outer() -> i64 {
                    struct Tally;
                    impl Tally {
                        fn total(&self) -> i64 {
                            fn helper(step: i64) -> i64 {
                                step + 1
                            }
                            helper(1)
                        }
                    }
                    Tally.total()
                }
                """,
                [5],
            ),
            (
                "mod.js",
                """
                function outer(count) {
                  class Box {
                    total() {
                      function helper(step) {
                        return step + 1;
                      }
                      return helper(count);
                    }
                  }
                  return new Box().total();
                }
                """,
                [4],
            ),
        ]
        for index, (path, source, expected) in enumerate(cases):
            with self.subTest(case=index, path=path):
                self.assertEqual(lines_of(run(source, path), "nested-fn"), expected)

    def test_named_declarations_inside_closures_in_local_types_are_flagged(self) -> None:
        # A closure held directly by a type (a class field or property initializer) is a function
        # body, not a member, so a named declaration inside it is nested in a function.
        cases = [
            (
                "mod.js",
                """
                function outer(count) {
                  class Box {
                    handle = () => {
                      function helper(step) {
                        return step + 1;
                      }
                      return helper(count);
                    };
                  }
                  return new Box().handle();
                }
                """,
                [4],
            ),
            (
                "mod.js",
                """
                function outer(count) {
                  class Box {
                    handle = function () {
                      function helper(step) {
                        return step + 1;
                      }
                      return helper(count);
                    };
                  }
                  return new Box().handle();
                }
                """,
                [4],
            ),
            (
                "Mod.swift",
                """
                func outer(count: Int) -> Int {
                    class Box {
                        var handle: () -> Int = {
                            func helper() -> Int { 1 }
                            return helper()
                        }()
                    }
                    return Box().handle
                }
                """,
                [4],
            ),
        ]
        for index, (path, source, expected) in enumerate(cases):
            with self.subTest(case=index, path=path):
                self.assertEqual(lines_of(run(source, path), "nested-fn"), expected)

    def test_local_computed_property_is_not_a_nested_function(self) -> None:
        source = """
            func outer() -> Int {
                var total: Int {
                    return 3
                }
                return total
            }
            """
        self.assertEqual(lines_of(run(source, "Mod.swift"), "nested-fn"), [])

    def test_parse_error_regions_never_produce_nested_fn(self) -> None:
        swift_fake = """
            func outer(v: Int) -> Int {
                class Box { func fake() -> Int { 1 } var w: Int { 2 } init() {} }
                return v
            }
            """
        parsed = build_parsed_file(
            textwrap.dedent(swift_fake).lstrip("\n"), "Mod.swift", "Mod.swift"
        )
        self.assertIn("function_declaration", types_under_errors(parsed.blocks[0].root_node))
        self.assertEqual(lines_of(run(swift_fake, "Mod.swift"), "nested-fn"), [])

        python_broken = """
            def outer(v):
                def broken(:
                    return v
                def inner(q):
                    return q
                return inner(v)
            """
        self.assertEqual(lines_of(run(python_broken, "mod.py"), "nested-fn"), [])

    def test_nested_def_in_a_method_of_a_local_class_is_reported_once(self) -> None:
        # The method `go` is a member of the local class, not a nested function, but a def inside it
        # is a nested function of `outer`. Report it once, even now that `go` is a root of its own.
        source = """
            def outer(items, flag):
                class Worker:
                    def go(self, rows):
                        def helper(row):
                            return row
                        return [helper(row) for row in rows if flag]
                return Worker().go(items)
            """
        self.assertEqual(lines_of(run(source, "mod.py"), "nested-fn"), [4])


class RustCfgNestedFnTests(unittest.TestCase):
    def test_cfg_gated_nested_fn_is_a_platform_shim_and_not_flagged(self) -> None:
        source = """
        pub fn outer() -> u8 {
            #[cfg(unix)]
            fn imp() -> u8 {
                1
            }
            #[cfg(windows)]
            /// Windows variant of the shim.
            fn imp() -> u8 {
                2
            }
            imp()
        }
        """
        self.assertEqual(lines_of(run(source, "src/lib.rs"), "nested-fn"), [])

    def test_nested_fn_with_a_non_cfg_attribute_stays_flagged(self) -> None:
        source = """
        pub fn outer() -> u8 {
            #[inline]
            fn helper() -> u8 {
                1
            }
            helper()
        }
        """
        self.assertEqual(lines_of(run(source, "src/lib.rs"), "nested-fn"), [3])

    def test_nested_fn_without_any_attribute_stays_flagged(self) -> None:
        source = """
        pub fn outer() -> u8 {
            fn helper() -> u8 {
                1
            }
            helper()
        }
        """
        self.assertEqual(lines_of(run(source, "src/lib.rs"), "nested-fn"), [2])

    def test_helper_nested_inside_a_cfg_gated_shim_is_still_flagged(self) -> None:
        source = """
        pub fn outer() -> u8 {
            #[cfg(unix)]
            fn imp() -> u8 {
                fn inner() -> u8 {
                    1
                }
                inner()
            }
            imp()
        }
        """
        self.assertEqual(lines_of(run(source, "src/lib.rs"), "nested-fn"), [4])


class NestedTernaryTests(unittest.TestCase):
    def test_c_gnu_elvis_is_not_a_nested_ternary(self) -> None:
        source = """
            int pick(int primary, int fallback, int last) {
                int chosen = primary ?: fallback;
                int ranked = (primary ?: fallback) ?: last;
                int guarded = (primary > 0 ? primary : fallback) ?: last;
                int inside = primary > 0 ? (fallback ?: last) : last;
                return chosen + ranked + guarded + inside;
            }
            """
        self.assertEqual(lines_of(run(source, "mod.c"), "nested-ternary"), [])

    def test_flat_else_chains_of_two_conditions_are_not_nested(self) -> None:
        # Each else-position ternary continues one chain, a ladder like a switch, not nesting. Two
        # conditions are the most a flat chain may hold (see the three-condition test below).
        c_chain = """
            int pick(int a, int b, int c) {
                return a ? b : b > c ? b : c;
            }
            """
        chains = {
            "mod.c": c_chain,
            "mod.py": "value = 1 if a else 2 if b else 3\n",
            "mod.ts": "const v = a ? 1 : b ? 2 : 3;\n",
            # tree-sitter-swift reads this chain left-associatively; a bare condition is no nesting.
            "Mod.swift": "let v = a ? 1 : b ? 2 : 3\n",
        }
        for path, source in chains.items():
            with self.subTest(path=path):
                self.assertEqual(lines_of(run(source, path), "nested-ternary"), [])

    def test_flat_chain_of_three_conditions_is_flagged_once_at_its_head(self) -> None:
        # A 3rd condition in a flat else-chain flags it: switch/match or a lookup table instead.
        cases = [
            ("mod.ts", "const v = a ? 1 : b ? 2 : c ? 3 : 4;\n", [1]),
            ("mod.py", "value = 1 if a else 2 if b else 3 if c else 4\n", [1]),
            # Swift's left-associated reading `((a ? 1 : b) ? 2 : c) ? 3 : 4` is the same chain.
            ("Mod.swift", "let v = a ? 1 : b ? 2 : c ? 3 : 4\n", [1]),
            (
                "mod.c",
                "int pick(int a, int b, int c, int d) {\n"
                "    return a ? 1 : b ? 2 : c ? 3 : 4;\n}\n",
                [2],
            ),
            # One finding at the head line however the chain is laid out.
            (
                "mod.c",
                "int pick(int a, int b, int c) {\n"
                "    return a ? 1\n        : b ? 2\n        : c ? 3 : 4;\n}\n",
                [2],
            ),
        ]
        for path, source, expected in cases:
            with self.subTest(path=path, source=source):
                found = run(source, path)
                self.assertEqual(lines_of(found, "nested-ternary"), expected)
                messages = [entry.message for entry in found if entry.category == "nested-ternary"]
                self.assertTrue(all("switch/match or a lookup table" in text for text in messages))

    def test_swift_parenthesised_ternary_nests(self) -> None:
        # Swift parses `(x)` as a one-element tuple_expression, so grouping still exposes a nested
        # ternary in a consequence (line 1) or a condition (line 2). A two-element tuple does not.
        source = """
            let consequence = a1 ? (b1 ? 1 : 2) : 3
            let condition = (a1 ? true : false) ? 1 : 2
            let pair = (a1 ? 1 : 2, b1) ? 3 : 4
            """
        self.assertEqual(lines_of(run(source, "Mod.swift"), "nested-ternary"), [1, 2])

    def test_nesting_in_condition_or_consequence_is_reported_once_per_outermost(self) -> None:
        # Line 2 nests in the condition. Line 3 nests in the consequence: three ternaries, one
        # finding at the outermost. Line 4 is a flat else-chain and stays unflagged.
        source = """
            int pick(int a, int b, int c) {
                int first = (a ? b : c) ? a : b;
                int second = a ? (b ? (c ? a : b) : c) : b;
                int third = a ? b : b > c ? b : c;
                return first + second + third;
            }
            """
        self.assertEqual(lines_of(run(source, "mod.c"), "nested-ternary"), [2, 3])

    def test_c_real_nested_ternary_is_still_flagged(self) -> None:
        source = """
            int pick(int a, int b, int c) {
                return a ? (b > c ? b : c) : c;
            }
            """
        self.assertEqual(lines_of(run(source, "mod.c"), "nested-ternary"), [2])

    def test_c_error_recovered_ternary_is_not_hidden_as_an_elvis(self) -> None:
        # Tree-sitter drops the consequence of `a ? ) : b` under a parse error. The node has no
        # consequence field, but it is a ternary sitting in the condition: it must be flagged.
        source = """
            int pick(int a, int b, int c, int d) {
                return (a ? ) : b) ? c : d;
            }
            """
        parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), "mod.c", "mod.c")
        self.assertEqual(error_conditionals_without_consequence(parsed.blocks[0].root_node), [2])
        self.assertEqual(lines_of(run(source, "mod.c"), "nested-ternary"), [2])

    def test_python_conditional_without_field_names_is_still_nested(self) -> None:
        # Python's conditional_expression has no field names; the consequence is its first operand.
        source = "value = (1 if a else 2) if b else 3\n"
        self.assertEqual(lines_of(run(source, "mod.py"), "nested-ternary"), [1])


if __name__ == "__main__":
    unittest.main()
