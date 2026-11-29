"""CANON-05/guard-clause detectors: an else after a branch that always exits, and a function body
that is one wrapping if. An expression-valued if, an else-if chain and a match arm are not flagged."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source, parse
from topdown.core.rule_table import ROWS_BY_KEY
from topdown.core.rules.canon05_guard import else_after_exit_lines, wrapping_if_findings


class TestElseAfterExit(unittest.TestCase):
    def _lines(self, source: str, path: str) -> list[int]:
        return else_after_exit_lines(parse(source, path).blocks[0])

    def test_python_else_after_return(self) -> None:
        source = (
            "def f(x):\n    if x:\n        return 1\n    else:\n        y = 2\n        return y\n"
        )
        self.assertEqual(self._lines(source, "a.py"), [4])

    def test_ts_else_after_throw(self) -> None:
        source = (
            "function f(x) {\n  if (x) {\n    throw new Error('x');\n  } else {\n    g();\n  }\n}\n"
        )
        self.assertEqual(self._lines(source, "a.ts"), [4])

    def test_rust_else_after_return(self) -> None:
        source = "fn f(x: i32) -> i32 {\n    if x > 0 {\n        return 1;\n    } else {\n        g();\n    }\n    0\n}\n"
        self.assertEqual(self._lines(source, "a.rs"), [4])

    def test_swift_else_after_return(self) -> None:
        source = "func f(x: Int) -> Int {\n    if x > 0 {\n        return 1\n    } else {\n        g()\n    }\n    return 0\n}\n"
        self.assertEqual(self._lines(source, "a.swift"), [4])

    def test_go_else_after_return(self) -> None:
        source = "package a\nfunc f(x int) int {\n\tif x > 0 {\n\t\treturn 1\n\t} else {\n\t\tg()\n\t}\n\treturn 0\n}\n"
        self.assertEqual(self._lines(source, "a.go"), [5])

    def test_c_and_zig_else_after_return(self) -> None:
        c_source = "int f(int x) {\n    if (x > 0) {\n        return 1;\n    } else {\n        g();\n    }\n    return 0;\n}\n"
        zig_source = "fn f(x: i32) i32 {\n    if (x > 0) {\n        return 1;\n    } else {\n        g();\n    }\n    return 0;\n}\n"
        self.assertEqual(self._lines(c_source, "a.c"), [4])
        self.assertEqual(self._lines(zig_source, "a.zig"), [4])

    def test_loop_continue_counts(self) -> None:
        source = "def f(xs):\n    for x in xs:\n        if x:\n            continue\n        else:\n            g(x)\n"
        self.assertEqual(self._lines(source, "a.py"), [5])

    def test_audit_pyramid_depth_two(self) -> None:
        source = "def f(a, b):\n    if a:\n        if b:\n            return 1\n        else:\n            return 2\n    return 3\n"
        self.assertEqual(self._lines(source, "a.py"), [5])

    def test_else_if_chain_not_flagged(self) -> None:
        python = "def f(x):\n    if x > 1:\n        return 1\n    elif x:\n        return 2\n    else:\n        return 3\n"
        ts = "function f(x, y) {\n  if (x) {\n    return 1;\n  } else if (y) {\n    return 2;\n  } else {\n    g();\n  }\n}\n"
        self.assertEqual(self._lines(python, "a.py"), [])
        self.assertEqual(self._lines(ts, "a.ts"), [])

    def test_if_value_not_flagged(self) -> None:
        source = "fn f(c: bool) -> i32 {\n    let v = if c { return 0; } else { 1 };\n    v\n}\n"
        self.assertEqual(self._lines(source, "a.rs"), [])

    def test_non_exiting_branch_not_flagged(self) -> None:
        source = "def f(x):\n    if x:\n        g()\n    else:\n        h()\n"
        self.assertEqual(self._lines(source, "a.py"), [])

    def test_rust_tail_if_flags(self) -> None:
        source = "fn f(c: bool) -> i32 {\n    if c {\n        return 1;\n    } else {\n        2\n    }\n}\n"
        self.assertEqual(self._lines(source, "src/a.rs"), [4])

    def test_match_arms_that_return_not_flagged(self) -> None:
        source = "fn f(x: Option<i32>) -> i32 {\n    match x {\n        Some(v) => return v,\n        None => {}\n    }\n    0\n}\n"
        self.assertEqual(self._lines(source, "a.rs"), [])

    def test_swift_if_expression_value_not_flagged(self) -> None:
        source = "func f(c: Bool) -> Int {\n    let v = if c { 1 } else { 2 }\n    guard c else { return 0 }\n    return v\n}\n"
        block = parse(source, "Sources/A.swift").blocks[0]
        self.assertEqual(else_after_exit_lines(block), [])
        self.assertEqual(wrapping_if_findings(block), [])

    def test_ts_inline_else_after_return_flags(self) -> None:
        source = "function f(x) {\n  if (x) return 1; else g();\n}\n"
        self.assertEqual(self._lines(source, "a.ts"), [2])

    def test_swift_empty_then_block_not_flagged(self) -> None:
        commented = "func f() {\n    if case .loaded = state {\n        // already loaded\n    } else {\n        reload()\n        return\n    }\n    g()\n}\n"
        bare = (
            "func f(c: Bool) {\n    if c {\n    } else {\n        g()\n        return\n    }\n}\n"
        )
        self.assertEqual(self._lines(commented, "a.swift"), [])
        self.assertEqual(self._lines(bare, "a.swift"), [])

    def test_zig_else_with_error_capture_not_flagged(self) -> None:
        capture_else = "fn f() !i32 {\n    if (r()) |v| {\n        return v;\n    } else |err| {\n        log(err);\n    }\n    return 0;\n}\n"
        both_exit = "fn f() !i32 {\n    if (r()) |v| {\n        return v;\n    } else |err| {\n        return handle(err);\n    }\n}\n"
        self.assertEqual(self._lines(capture_else, "a.zig"), [])
        self.assertEqual(self._lines(both_exit, "a.zig"), [])

    def test_zig_optional_capture_plain_else_still_flagged(self) -> None:
        source = "fn f(o: ?i32) i32 {\n    if (o) |v| {\n        return v;\n    } else {\n        g();\n    }\n    return 0;\n}\n"
        self.assertEqual(self._lines(source, "a.zig"), [4])


class TestWrappingIf(unittest.TestCase):
    def _findings(self, source: str, path: str) -> list[tuple[int, str]]:
        return wrapping_if_findings(parse(source, path).blocks[0])

    def test_python_body_one_if(self) -> None:
        source = 'def f(x):\n    """Doc."""\n    if x:\n        g(x)\n        h(x)\n'
        self.assertEqual(self._findings(source, "a.py"), [(3, "f")])

    def test_audit_two_nested_ifs(self) -> None:
        source = "def f(a, b):\n    if a:\n        if b:\n            g()\n"
        self.assertEqual(self._findings(source, "a.py"), [(2, "f")])

    def test_swift_if_let_body(self) -> None:
        source = "func f(x: Int?) {\n    if let y = x {\n        g(y)\n        h(y)\n    }\n}\n"
        self.assertEqual(self._findings(source, "a.swift"), [(2, "f")])

    def test_rust_method_body(self) -> None:
        source = "struct S;\nimpl S {\n    fn f(&self, x: bool) {\n        if x {\n            g();\n            h();\n        }\n    }\n}\n"
        self.assertEqual(self._findings(source, "a.rs"), [(4, "f")])

    def test_go_wrapping_if_flags(self) -> None:
        source = "package a\nfunc f(x int) {\n\tif x > 0 {\n\t\tg()\n\t\th()\n\t}\n}\n"
        self.assertEqual(self._findings(source, "a.go"), [(3, "f")])

    def test_c_wrapping_if_flags(self) -> None:
        source = "void f(int x) {\n    if (x > 0) {\n        g();\n        h();\n    }\n}\n"
        self.assertEqual(self._findings(source, "a.c"), [(2, "f")])

    def test_single_statement_guard_not_flagged(self) -> None:
        source = "def walk(node):\n    if node.child:\n        walk(node.child)\n"
        self.assertEqual(self._findings(source, "a.py"), [])

    def test_if_with_else_not_wrapping(self) -> None:
        source = "def f(x):\n    if x:\n        g(x)\n        h(x)\n    else:\n        k(x)\n"
        self.assertEqual(self._findings(source, "a.py"), [])

    def test_two_statements_not_wrapping(self) -> None:
        source = "def f(x):\n    if x:\n        g(x)\n    return 1\n"
        self.assertEqual(self._findings(source, "a.py"), [])


class TestGuardRule(unittest.TestCase):
    def _guard_findings(self, source: str, path: str) -> list:
        return [
            entry
            for entry in check_source(source, path)
            if entry.rule == "CANON-05" and entry.category == "guard-clause"
        ]

    def test_check_source_reports_warn(self) -> None:
        source = "def f(x):\n    if x:\n        return 1\n    else:\n        return 2\n"
        findings = self._guard_findings(source, "a.py")
        self.assertEqual([entry.line for entry in findings], [4])
        self.assertEqual(findings[0].level, "warn")
        self.assertEqual(
            findings[0].message,
            "else after a branch that always exits (return/throw/break/continue) -> drop the else and un-indent its body.",
        )

    def test_swift_wrap_message_says_guard(self) -> None:
        source = "func f(x: Int?) {\n    if let y = x {\n        g(y)\n        h(y)\n    }\n}\n"
        findings = self._guard_findings(source, "a.swift")
        self.assertEqual(len(findings), 1)
        self.assertIn("guard", findings[0].message)
        self.assertIn("'f' wraps its whole body", findings[0].message)

    def test_error_tree_if_not_flagged(self) -> None:
        # The parser could not read switch/try/catch here: ERROR nodes sit inside the if, so neither
        # detector reports on it (as canon05_flow.check_nested_fn skips a has_error entry).
        non_rust_keywords = (
            "pub fn non_rust_ctrl(a: bool, b: bool) -> i64 {\n"
            "    if a {\n"
            "        if b {\n"
            "            switch {\n"
            "                try {\n"
            "                    catch {\n"
            "                        return 1;\n"
            "                    }\n"
            "                }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "    0\n"
            "}\n"
        )
        error_else = "pub fn f(x: bool) -> i64 {\n    if x {\n        return 1;\n    } else {\n        switch {\n            try {\n        }\n    }\n    0\n}\n"
        self.assertEqual(self._guard_findings(non_rust_keywords, "nonrust.rs"), [])
        self.assertEqual(self._guard_findings(error_else, "error_else.rs"), [])
        # Control: the same wrapping shape on valid Rust still flags.
        valid_wrap = "pub fn f(c: bool) {\n    if c {\n        g();\n        h();\n    }\n}\n"
        self.assertEqual([entry.line for entry in self._guard_findings(valid_wrap, "ok.rs")], [2])

    def test_row_is_promotable_warn(self) -> None:
        row = ROWS_BY_KEY["CANON-05/guard-clause"]
        self.assertEqual(row.default_level, "warn")
        self.assertIs(row.promotable, True)


if __name__ == "__main__":
    unittest.main()
