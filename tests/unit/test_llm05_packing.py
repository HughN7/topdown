"""LLM-05/line-packing per language: STATEMENT roles, sequences and inline conditional bodies."""

from __future__ import annotations

import textwrap
import unittest

from tests.support.twins import assert_exempt, rule_findings
from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import llm05_gaming
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()


def packed_lines(source: str, path: str) -> list[int]:
    parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)
    found = evaluate_parsed_file(
        parsed, DEFAULT, block_rules=llm05_gaming.BLOCK_RULES, file_rules=()
    )
    return [violation.line for violation in found if violation.category == "line-packing"]


class PythonPackingTests(unittest.TestCase):
    def test_two_statements_on_one_line_are_packed(self) -> None:
        source = "def f(x):\n    a = 1; b = 2\n    return a + b + x\n"
        self.assertEqual(packed_lines(source, "src/p.py"), [2])

    def test_single_jump_inline_guard_is_not_packed(self) -> None:
        guards = "def f(x):\n    if x: return 1\n    if y: raise E\n    return 0\n"
        self.assertEqual(packed_lines(guards, "src/p.py"), [])

    def test_inline_call_or_assignment_body_is_flagged(self) -> None:
        self.assertEqual(packed_lines("def f(x):\n    if x: a()\n    return 0\n", "src/p.py"), [2])
        self.assertEqual(
            packed_lines("def f(x):\n    if x: a = 1\n    return 0\n", "src/p.py"), [2]
        )
        self.assertEqual(packed_lines("def f(x):\n    if x: a = 1; b = 2\n", "src/p.py"), [2])

    def test_single_statement_block_and_declaration_are_not_packed(self) -> None:
        self.assertEqual(packed_lines("def f(x): return x\n", "src/p.py"), [])
        self.assertEqual(packed_lines("LIMIT = 1 << 16\n", "src/p.py"), [])
        self.assertEqual(packed_lines("f = lambda y: y + 1\n", "src/p.py"), [])

    def test_multi_line_if_body_and_ternary_pair_are_not_flagged(self) -> None:
        multi_line = "def f(x):\n    if x:\n        return 1\n    return 0\n"
        self.assertEqual(packed_lines(multi_line, "src/p.py"), [])
        ternaries = "x = (1 if a else 2) + (3 if b else 4)\n"
        self.assertEqual(packed_lines(ternaries, "src/p.py"), [])


class TypeScriptPackingTests(unittest.TestCase):
    def test_two_declarations_on_one_line_are_packed(self) -> None:
        source = (
            "function f(x: number): number {\n  const a = 1; let b = 2;\n  return a + b + x;\n}\n"
        )
        self.assertEqual(packed_lines(source, "src/t.ts"), [2])

    def test_single_jump_inline_guard_is_not_packed(self) -> None:
        guards = (
            "function f(x: number): number {\n"
            "  if (x) return 1;\n"
            "  if (x) throw e;\n"
            "  return 0;\n"
            "}\n"
        )
        self.assertEqual(packed_lines(guards, "src/t.ts"), [])

    def test_inline_call_body_without_braces_is_flagged(self) -> None:
        source = "function f(x: number): number {\n  if (x) g();\n  return 0;\n}\n"
        self.assertEqual(packed_lines(source, "src/t.ts"), [2])

    def test_braced_one_liner_and_single_statement_arrow_are_not_flagged(self) -> None:
        braced = "function f(x: number): number {\n  if (x) { return 1; }\n  return 0;\n}\n"
        self.assertEqual(packed_lines(braced, "src/t.ts"), [])
        arrow_block = "const run = (x: number) => { g(x); };\n"
        self.assertEqual(packed_lines(arrow_block, "src/t.ts"), [])
        single_expression = "const inc = (y: number) => y + 1;\n"
        self.assertEqual(packed_lines(single_expression, "src/t.ts"), [])


class JavaScriptPackingTests(unittest.TestCase):
    def test_statement_packing_and_inline_else_are_flagged(self) -> None:
        packed = "function f(x) {\n  let a = 1; let b = 2;\n  return a + b + x;\n}\n"
        self.assertEqual(packed_lines(packed, "src/j.js"), [2])
        inline_else = "function f(x) {\n  if (x) a(); else return 2;\n  return 0;\n}\n"
        self.assertEqual(packed_lines(inline_else, "src/j.js"), [2])

    def test_single_jump_inline_guard_is_not_flagged(self) -> None:
        guard = "function f(x) {\n  if (x) return 1;\n  return 0;\n}\n"
        self.assertEqual(packed_lines(guard, "src/j.js"), [])
        self.assertEqual(packed_lines("function f(x) {\n  if (x) a();\n}\n", "src/j.js"), [2])


class RustPackingTests(unittest.TestCase):
    def test_two_statements_on_one_line_are_packed(self) -> None:
        source = "fn f(x: i64) -> i64 {\n    let a = 1; let b = 2;\n    a + b + x\n}\n"
        self.assertEqual(packed_lines(source, "src/r.rs"), [2])

    def test_unsafe_one_liner_with_trailing_semicolon_is_not_packed(self) -> None:
        self.assertEqual(packed_lines("fn f() {\n    unsafe { g() };\n}\n", "src/r.rs"), [])

    def test_braced_single_jump_guard_is_not_packed(self) -> None:
        guard = "fn f(x: i64) -> i64 {\n    if x > 0 { return 1; }\n    0\n}\n"
        self.assertEqual(packed_lines(guard, "src/r.rs"), [])

    def test_braced_call_then_jump_on_one_line_is_packed(self) -> None:
        source = "fn f(x: i64) -> i64 {\n    if x > 0 { a(); return 1; }\n    0\n}\n"
        self.assertEqual(packed_lines(source, "src/r.rs"), [2])

    def test_single_declaration_closure_and_attributed_item_are_not_packed(self) -> None:
        self.assertEqual(packed_lines("static LIMIT: u32 = 1 << 16;\n", "src/r.rs"), [])
        closure = "fn f() -> i64 {\n    let add = |y: i64| y + 1;\n    add(1)\n}\n"
        self.assertEqual(packed_lines(closure, "src/r.rs"), [])
        self.assertEqual(packed_lines("#[inline] pub fn fast() -> i64 { 1 }\n", "src/r.rs"), [])


class SwiftPackingTests(unittest.TestCase):
    def test_two_statements_on_one_line_are_packed(self) -> None:
        source = "func f(x: Int) -> Int {\n    let a = 1; var b = 2\n    return a + b + x\n}\n"
        self.assertEqual(packed_lines(source, "src/s.swift"), [2])

    def test_static_declaration_and_single_block_statement_are_not_packed(self) -> None:
        declaration = (
            "struct Box {\n    static let includesVisible = CGSSpaceMask(rawValue: 1 << 16)\n}\n"
        )
        self.assertEqual(packed_lines(declaration, "src/s.swift"), [])
        block = "func f() {\n    unsafeCall { g() }\n}\n"
        self.assertEqual(packed_lines(block, "src/s.swift"), [])

    def test_single_expression_closure_is_not_packed(self) -> None:
        self.assertEqual(packed_lines("let add = { (y: Int) in y + 1 }\n", "src/s.swift"), [])

    def test_braced_single_jump_guard_is_not_packed(self) -> None:
        guard = "func f(x: Int) -> Int {\n    if x > 0 { return 1 }\n    return 0\n}\n"
        self.assertEqual(packed_lines(guard, "src/s.swift"), [])

    def test_braced_call_then_jump_on_one_line_is_packed(self) -> None:
        source = "func f(x: Int) -> Int {\n    if x > 0 { a(); return 1 }\n    return 0\n}\n"
        self.assertEqual(packed_lines(source, "src/s.swift"), [2])


class GoPackingTests(unittest.TestCase):
    def test_two_short_declarations_on_one_line_are_packed(self) -> None:
        source = "package p\n\nfunc f() int {\n\ta := 1; b := 2\n\treturn a + b\n}\n"
        self.assertEqual(packed_lines(source, "src/g.go"), [4])

    def test_braced_if_and_single_declaration_are_not_packed(self) -> None:
        # Go requires braces on every body, so a braced one-liner has no inline conditional.
        braced = "package p\n\nfunc f(x int) int {\n\tif x > 0 { return 1 }\n\treturn 0\n}\n"
        self.assertEqual(packed_lines(braced, "src/g.go"), [])
        self.assertEqual(packed_lines("package p\n\nvar limit = 1 << 16\n", "src/g.go"), [])

    def test_braced_call_then_jump_on_one_line_is_packed(self) -> None:
        source = "package p\n\nfunc f(x int) int {\n\tif x > 0 { a(); return 1 }\n\treturn 0\n}\n"
        self.assertEqual(packed_lines(source, "src/g.go"), [4])


class CPackingTests(unittest.TestCase):
    def test_single_jump_inline_guard_is_not_flagged(self) -> None:
        guards = "int f(int x) {\n  if (x) return 1;\n  if (x) goto out;\n  return 0;\n}\n"
        self.assertEqual(packed_lines(guards, "src/c.c"), [])

    def test_inline_call_body_without_braces_is_flagged(self) -> None:
        source = "void f(int x) {\n  if (x) g();\n}\n"
        self.assertEqual(packed_lines(source, "src/c.c"), [2])

    def test_braced_one_liner_is_not_flagged(self) -> None:
        braced = "int f(int x) {\n  if (x) { return 1; }\n  return 0;\n}\n"
        self.assertEqual(packed_lines(braced, "src/c.c"), [])
        self.assertEqual(packed_lines("void f(int x) {\n  if (x) { g(); }\n}\n", "src/c.c"), [])

    def test_macro_invocation_block_is_not_packed(self) -> None:
        # tree-sitter-c reads `scoped_guard (...) {` as an unterminated call plus a block (it also
        # records a parse error for that form, which this helper does not surface).
        source = "void f(int x) {\n  scoped_guard (raw, &x) {\n    g(x);\n    h(x);\n  }\n}\n"
        self.assertEqual(packed_lines(source, "src/c.c"), [])

    def test_packed_statements_inside_macro_block_and_terminated_call_block_are_flagged(
        self,
    ) -> None:
        inside = "void f(int x) {\n  scoped_guard (raw, &x) { g(x); h(x); }\n}\n"
        self.assertEqual(packed_lines(inside, "src/c.c"), [2])
        terminated = "void f(int x) {\n  g(x); { h(x); }\n}\n"
        self.assertEqual(packed_lines(terminated, "src/c.c"), [2])


class ZigPackingTests(unittest.TestCase):
    def test_two_declarations_on_one_line_are_packed(self) -> None:
        source = (
            "pub fn f(x: i64) i64 {\n"
            "    var a: i64 = 1; var b: i64 = 2;\n"
            "    return a + b + x;\n"
            "}\n"
        )
        self.assertEqual(packed_lines(source, "src/z.zig"), [2])

    def test_single_jump_inline_guard_is_not_flagged(self) -> None:
        guards = (
            "pub fn f(x: i64) i64 {\n"
            "    if (x > 0) return 2;\n"
            "    if (x > 0) return;\n"
            "    return x;\n"
            "}\n"
        )
        self.assertEqual(packed_lines(guards, "src/z.zig"), [])

    def test_single_line_inline_conditional_is_the_zig_fmt_idiom(self) -> None:
        source = "pub fn f(x: i64) i64 {\n    if (x > 0) g();\n    return x;\n}\n"
        self.assertEqual(packed_lines(source, "src/z.zig"), [])

    def test_braced_if_and_single_statement_test_block_are_not_flagged(self) -> None:
        braced = "pub fn f(x: i64) i64 {\n    if (x > 0) { return 2; }\n    return x;\n}\n"
        self.assertEqual(packed_lines(braced, "src/z.zig"), [])
        self.assertEqual(
            packed_lines('test "t" { try std.testing.expect(true); }\n', "src/z.zig"), []
        )


class BlockOpenerConditionTests(unittest.TestCase):
    """A condition line ending in an opening brace is not a packed body (all languages)."""

    def test_condition_line_opening_a_block_is_not_flagged(self) -> None:
        cases = [
            (
                "typescript",
                "src/t.ts",
                "function f(x: number): number {\n"
                "  if (x) lbl: {\n    g(x);\n  }\n  return 0;\n}\n",
            ),
            (
                "javascript",
                "src/j.js",
                "function f(x) {\n  if (x) lbl: {\n    g(x);\n  }\n  return 0;\n}\n",
            ),
            ("c", "src/c.c", "int f(int x) {\n  if (x) out: {\n    g(x);\n  }\n  return 0;\n}\n"),
            (
                "zig",
                "src/z.zig",
                "pub fn f(x: i64) void {\n    if (x <= 10) runtime: {\n        h();\n    }\n}\n",
            ),
        ]
        for language, path, source in cases:
            with self.subTest(language=language, source=source):
                self.assertEqual(packed_lines(source, path), [])

    # [L0] One change (a second statement on the labelled block's body line) is packed
    def test_second_statement_in_a_labelled_block_body_is_packed(self) -> None:
        exempt = (
            "function f(x: number): number {\n  if (x) lbl: {\n    g(x);\n  }\n  return 0;\n}\n"
        )
        assert_exempt(
            self,
            lambda text: rule_findings(text, "src/t.ts", "LLM-05"),
            exempt.replace("    g(x);\n", "    g(x); h(x);\n"),
            exempt,
            expected=(3, "LLM-05/line-packing"),
        )


class ElseBranchBlockTests(unittest.TestCase):
    """An else branch's own block on the condition line does not exempt the inline consequence."""

    def test_inline_consequence_before_an_else_block_is_flagged(self) -> None:
        cases = [
            (
                "typescript",
                "src/t.ts",
                "function f(flag: boolean): void {\n"
                "  if (flag) foo(); else {\n    bar();\n  }\n}\n",
            ),
            (
                "javascript",
                "src/j.js",
                "function f(flag) {\n  if (flag) foo(); else {\n    bar();\n  }\n}\n",
            ),
            ("c", "src/c.c", "void f(int flag) {\n  if (flag) foo(); else {\n    bar();\n  }\n}\n"),
            (
                "zig",
                "src/z.zig",
                "pub fn f(flag: bool) void {\n"
                "    if (flag) foo() else {\n        bar();\n    }\n}\n",
            ),
            (
                "zig",
                "src/z.zig",
                "pub fn f(x: ?i64) void {\n"
                "    if (x) |v| g(v) else |e| {\n        h(e);\n    }\n}\n",
            ),
        ]
        for language, path, source in cases:
            with self.subTest(language=language, source=source):
                self.assertEqual(packed_lines(source, path), [2])

    def test_braced_consequence_before_an_else_block_is_not_flagged(self) -> None:
        cases = [
            (
                "typescript",
                "src/t.ts",
                "function f(flag: boolean): void {\n"
                "  if (flag) { foo(); } else {\n    bar();\n  }\n}\n",
            ),
            (
                "javascript",
                "src/j.js",
                "function f(flag) {\n  if (flag) { foo(); } else {\n    bar();\n  }\n}\n",
            ),
            (
                "c",
                "src/c.c",
                "void f(int flag) {\n  if (flag) { foo(); } else {\n    bar();\n  }\n}\n",
            ),
            (
                "zig",
                "src/z.zig",
                "pub fn f(flag: bool) void {\n"
                "    if (flag) { foo(); } else {\n        bar();\n    }\n}\n",
            ),
        ]
        for language, path, source in cases:
            with self.subTest(language=language, source=source):
                self.assertEqual(packed_lines(source, path), [])

    def test_else_if_chain_flags_its_inline_consequence_only(self) -> None:
        source = "function f(a, b) {\n  if (a) foo(); else if (b) {\n    bar();\n  }\n}\n"
        self.assertEqual(packed_lines(source, "src/j.js"), [2])

    def test_inline_body_on_a_line_that_does_not_open_a_block_still_flags(self) -> None:
        # A literal's `{` (Python dict, Zig `.{`) opens no block, so its inline body still flags.
        cases = [
            (
                "python",
                "src/p.py",
                "def f(x):\n    if x: d = {\n        'a': 1,\n    }\n    return d\n",
            ),
            ("python", "src/p.py", "def f(x):\n    if x: y = 1\n    return 0\n"),
            (
                "zig",
                "src/z.zig",
                "pub fn f(x: i64) void {\n    if (x > 0) y = .{\n        1,\n    };\n}\n",
            ),
            (
                "typescript",
                "src/t.ts",
                "function f(x: number): number {\n  if (x) g(x);\n  return 0;\n}\n",
            ),
            ("javascript", "src/j.js", "function f(x) {\n  if (x) g(x);\n  return 0;\n}\n"),
            ("c", "src/c.c", "int f(int x) {\n  if (x) y = 1;\n  return 0;\n}\n"),
            (
                "zig",
                "src/z.zig",
                "pub fn f(x: i64) void {\n    if (x > 0) g() else\n        h();\n}\n",
            ),
        ]
        for language, path, source in cases:
            with self.subTest(language=language, source=source):
                self.assertEqual(packed_lines(source, path), [2])


class FormatterInlineIfTests(unittest.TestCase):
    """zig fmt keeps a single-line `if (c) stmt;`, so that form is not packing (Zig only)."""

    def test_single_line_zig_conditional_with_capture_is_not_flagged(self) -> None:
        source = (
            "pub fn f(self: *S) void {\n    if (self.device) |dev| dev.deinit(self.alloc);\n}\n"
        )
        self.assertEqual(packed_lines(source, "src/z.zig"), [])

    def test_single_line_inline_conditional_still_flags_outside_zig(self) -> None:
        cases = [
            ("python", "src/p.py", "def f(x):\n    if x: y = 1\n    return 0\n"),
            ("c", "src/c.c", "int f(int x) {\n  if (x) y = 1;\n  return 0;\n}\n"),
        ]
        for language, path, source in cases:
            with self.subTest(language=language):
                self.assertEqual(packed_lines(source, path), [2])

    def test_multi_line_zig_inline_conditional_still_flags(self) -> None:
        source = "pub fn f(x: i64) void {\n    if (x > 0) g() else\n        h();\n}\n"
        self.assertEqual(packed_lines(source, "src/z.zig"), [2])


class ZigOpenCallTests(unittest.TestCase):
    """zig fmt keeps `if (c) f(` on the condition line when its arguments continue below (Zig)."""

    def test_call_whose_arguments_continue_on_later_lines_is_not_flagged(self) -> None:
        cases = [
            "pub fn f(self: *S, style: S) void {\n"
            "    if (style.strikethrough) self.add(\n        @intCast(x),\n    );\n}\n",
            "pub fn f(args: []u8) !void {\n"
            '    if (args.len != 7) fatal(\n        "use",\n        .{},\n    );\n}\n',
            "pub fn f(self: *S, pat: P) void {\n"
            "    if (self.bold) assert(pat.add(\n        .weight,\n        false,\n    ));\n}\n",
            "pub fn f(x: i64) void {\n    if (x > 0) g(.{\n        1,\n    });\n}\n",
            "pub fn f(x: ?i64) void {\n    if (x) |v| k(\n        v,\n    );\n}\n",
            "pub fn f(self: *S) void {\n"
            "    if (on) self.add(\n        1,\n    ) catch |err| {\n"
            "        log(err);\n    };\n}\n",
        ]
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(packed_lines(source, "src/z.zig"), [])

    # [L0] One change (a statement after a one-line call on the condition line) is packed
    def test_statement_after_a_one_line_call_on_the_condition_line_is_packed(self) -> None:
        exempt = (
            "pub fn f(self: *S, style: S) void {\n"
            "    if (style.strikethrough) self.add(@intCast(x));\n}\n"
        )
        assert_exempt(
            self,
            lambda text: rule_findings(text, "src/z.zig", "LLM-05"),
            exempt.replace("));\n", ")); self.dirty = true;\n"),
            exempt,
            expected=(2, "LLM-05/line-packing"),
        )


class OpenCallStillFlaggedTests(unittest.TestCase):
    """A call opening on a condition line and continuing below still flags outside Zig."""

    def test_multi_line_call_body_on_the_condition_line_still_flags(self) -> None:
        cases = [
            ("c", "src/c.c", "int f(int x) {\n  if (x) g(\n    x,\n  );\n  return 0;\n}\n"),
            (
                "typescript",
                "src/t.ts",
                "function f(x: number): number {\n  if (x) g(\n    x,\n  );\n  return 0;\n}\n",
            ),
            ("python", "src/p.py", "def f(x):\n    if x: g(\n        x,\n    )\n    return 0\n"),
        ]
        for language, path, source in cases:
            with self.subTest(language=language):
                self.assertEqual(packed_lines(source, path), [2])


class ZigCapturePackingTests(unittest.TestCase):
    """A line that holds only a payload capture is not an inline conditional body (Zig only)."""

    def test_capture_only_line_is_not_flagged(self) -> None:
        source = "pub fn f(x: ?i64) i64 {\n    if (x) |v|\n        k(v);\n    return 0;\n}\n"
        self.assertEqual(packed_lines(source, "src/z.zig"), [])

    def test_inline_body_after_a_capture_on_a_multi_line_clause_still_flags(self) -> None:
        source = (
            "pub fn f(x: ?i64) i64 {\n    if (x) |v| g(v) else\n        h();\n    return 0;\n}\n"
        )
        self.assertEqual(packed_lines(source, "src/z.zig"), [2])


class CAttributeDeclarationTests(unittest.TestCase):
    """A C declaration holding an attribute or macro token (`__aligned`) is one declaration."""

    def test_declaration_with_attribute_token_is_not_packed(self) -> None:
        aligned = "void f(void)\n{\n\tu8 keystream[16] __aligned(__alignof__(long));\n"
        cases = [
            (aligned + "\tg(keystream);\n}\n", "src/aes.c"),
            ("static inline __init struct node *add(int x)\n{\n\treturn 0;\n}\n", "src/boot.c"),
            ("static __always_inline void __init arch_init(void)\n{\n\tg();\n}\n", "src/pq.c"),
        ]
        for source, path in cases:
            with self.subTest(source=source):
                self.assertEqual(packed_lines(source, path), [])

    def test_packed_declarations_without_attribute_tokens_still_flag(self) -> None:
        source = "int f(int x) {\n  int a = 1; int b = 2;\n  return a + b + x;\n}\n"
        self.assertEqual(packed_lines(source, "src/c.c"), [2])

    def test_attribute_token_rule_is_c_only(self) -> None:
        source = "def f(x):\n    a = __file__; b = 2\n    return a\n"
        self.assertEqual(packed_lines(source, "src/p.py"), [2])


class CNestedBlockAndMacroTests(unittest.TestCase):
    """C: a nested block opening on a declaration line, and a macro call tree-sitter misparses."""

    def test_declarations_opening_a_nested_block_are_not_packed(self) -> None:
        source = (
            "static void f(void)\n{\n"
            "\t{ u32 x32; u8 x33 = g(x30, &x32);\n"
            "\t{ u32 x35; u8 x36 = g(x33, &x35);\n"
            "\t{ u32 x49 = h(x36);\n"
            "\t}\n\t}\n\t}\n}\n"
        )
        self.assertEqual(packed_lines(source, "src/c.c"), [])

    def test_packed_declarations_in_a_function_body_and_calls_in_a_nested_block_still_flag(
        self,
    ) -> None:
        function_body = "void f(void) { int a = 1; int b = 2; }\n"
        self.assertEqual(packed_lines(function_body, "src/c.c"), [1])
        nested_calls = "void f(int x) {\n  if (x) { g(x); h(x); }\n}\n"
        self.assertEqual(packed_lines(nested_calls, "src/c.c"), [2])

    def test_unparsed_macro_call_with_a_statement_expression_is_not_packed(self) -> None:
        source = "void f(void)\n{\n\tcontext_unsafe(do { } while (0)); /* void statements */\n}\n"
        self.assertEqual(packed_lines(source, "src/c.c"), [])

    def test_statements_packed_after_a_parsed_call_still_flag(self) -> None:
        source = "void f(void)\n{\n\tg(x); h(x);\n}\n"
        self.assertEqual(packed_lines(source, "src/c.c"), [3])


if __name__ == "__main__":
    unittest.main()
