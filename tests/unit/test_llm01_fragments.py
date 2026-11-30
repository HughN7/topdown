"""LLM-01 fragments: trampoline and single-use-tiny shapes, and the LLM-05/gaming-name overlap."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import llm01_fragments, llm05_gaming
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()
BOTH = (*llm01_fragments.BLOCK_RULES, *llm05_gaming.BLOCK_RULES)


def src(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def fragment_hits(source: str, path: str, rules: tuple[object, ...]) -> list[tuple[int, str]]:
    parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)
    found = evaluate_parsed_file(parsed, DEFAULT, block_rules=rules, file_rules=())
    return [(violation.line, violation.category or "") for violation in found]


def llm01_hits(source: str, path: str) -> list[tuple[int, str]]:
    return fragment_hits(source, path, llm01_fragments.BLOCK_RULES)


def padded_helper(count: int) -> str:
    assignments = [f"    v{index} = value + {index}" for index in range(count - 1)]
    return src("def _wide(value):", *assignments, f"    return v{count - 2}")


class TrampolineTests(unittest.TestCase):
    def test_trampoline_flagged(self) -> None:
        source = src(
            "def forward(alpha, beta):",
            "    return impl(alpha, beta)",
            "",
            "def impl(alpha, beta):",
            "    return alpha + beta",
        )
        self.assertEqual(llm01_hits(source, "src/fwd.py"), [(1, "trampoline")])

    def test_trampoline_reordered_args_flagged(self) -> None:
        source = src(
            "def forward(alpha, beta):",
            "    return impl(beta=beta, alpha=alpha)",
            "",
            "def impl(alpha, beta):",
            "    return alpha + beta",
        )
        self.assertEqual(llm01_hits(source, "src/fwd.py"), [(1, "trampoline")])

    def test_adds_arg_not_trampoline(self) -> None:
        source = src(
            "def forward(alpha):",
            "    return impl(alpha, 2)",
            "",
            "def impl(alpha, beta):",
            "    return alpha + beta",
        )
        self.assertEqual(llm01_hits(source, "src/fwd.py"), [])

    def test_imposed_trait_impl_not_trampoline(self) -> None:
        trait = src(
            "trait Scale {",
            "    fn scale(factor: f64) -> f64;",
            "}",
            "struct Square;",
            "impl Scale for Square {",
            "    fn scale(factor: f64) -> f64 {",
            "        scale_square(factor)",
            "    }",
            "}",
            "fn scale_square(factor: f64) -> f64 {",
            "    factor * 2.0",
            "}",
        )
        inherent = trait.replace("impl Scale for Square", "impl Square")
        self.assertNotIn("trampoline", [category for _, category in llm01_hits(trait, "src/s.rs")])
        self.assertIn("trampoline", [category for _, category in llm01_hits(inherent, "src/s.rs")])


class SingleUseTinyTests(unittest.TestCase):
    def test_single_use_tiny_flagged(self) -> None:
        source = src(
            "def render(value):",
            "    line = _format_line(value)",
            "    return line.upper()",
            "",
            "def _format_line(value):",
            "    text = str(value)",
            "    return text + '!'",
        )
        self.assertEqual(llm01_hits(source, "src/r.py"), [(5, "single-use-tiny")])

    def test_ui_element_returning_helpers_not_flagged(self) -> None:
        cases = {
            "swift": (
                "src/a.swift",
                src(
                    "struct Screen {",
                    "    var body: some View { row(1) }",
                    '    private func row(_ item: Int) -> some View { Text("x").padding() }',
                    "}",
                ),
            ),
            "rust": (
                "src/a.rs",
                src(
                    "fn render(cx: i32) -> i32 { let item = render_item(cx); item.len() }",
                    "fn render_item(cx: i32) -> impl IntoElement { div().child(cx) }",
                ),
            ),
            "tsx": (
                "src/a.tsx",
                src(
                    "export function Screen(): JSX.Element { return renderRow(1); }",
                    "function renderRow(item: number): JSX.Element { return <b>{item}</b>; }",
                ),
            ),
        }
        for language, (path, source) in cases.items():
            with self.subTest(language=language):
                self.assertEqual(llm01_hits(source, path), [])

    def test_non_ui_return_still_flagged_in_rust(self) -> None:
        source = src(
            "fn render(cx: i32) -> i32 { let item = build(cx); item.len() }",
            'fn build(cx: i32) -> String { format!("{cx}") }',
        )
        self.assertEqual(llm01_hits(source, "src/a.rs"), [(2, "single-use-tiny")])

    def test_two_callers_ok(self) -> None:
        source = src(
            "def render(value):",
            "    line = _format_line(value)",
            "    return line.upper()",
            "",
            "def shout(value):",
            "    return _format_line(value).upper()",
            "",
            "def _format_line(value):",
            "    text = str(value)",
            "    return text + '!'",
        )
        self.assertEqual(llm01_hits(source, "src/r.py"), [])

    def test_branching_helper_ok(self) -> None:
        source = src(
            "def render(value):",
            "    line = _pick(value)",
            "    return line * 2",
            "",
            "def _pick(value):",
            "    if value:",
            "        return 1",
            "    return 2",
        )
        self.assertEqual(llm01_hits(source, "src/r.py"), [])

    def test_exported_ok(self) -> None:
        source = src(
            "export function render(value: number): number {",
            "  const line = formatLine(value);",
            "  return line * 2;",
            "}",
            "",
            "export function formatLine(value: number): number {",
            "  const text = value * 3;",
            "  return text + 1;",
            "}",
        )
        self.assertEqual(llm01_hits(source, "src/r.ts"), [])

    def test_four_lines_ok(self) -> None:
        source = src(
            "def render(value):",
            "    line = _wide(value)",
            "    return line * 2",
            "",
        ) + padded_helper(4)
        self.assertEqual(llm01_hits(source, "src/r.py"), [])


class GamingOverlapTests(unittest.TestCase):
    def test_gaming_name_hit_is_not_also_single_use(self) -> None:
        source = src(
            "def build(value):",
            "    line = _render_helper(value)",
            "    return line.upper()",
            "",
            "def _render_helper(value):",
            "    return str(value) + '!'",
        )
        self.assertEqual(fragment_hits(source, "src/b.py", BOTH), [(5, "gaming-name")])

    def test_four_line_gaming_helper_is_not_single_use(self) -> None:
        source = src(
            "def build(value):",
            "    line = _render_helper(value)",
            "    return line * 2",
            "",
        ) + padded_helper(4).replace("def _wide", "def _render_helper")
        self.assertEqual(fragment_hits(source, "src/b.py", BOTH), [(5, "gaming-name")])


# One builtin forwarder, one method-on-receiver forwarder, and one project forwarder per language.
# Only the project forwarder is a trampoline; the builtin and receiver forwarders are never flagged.
LANGUAGE_FORWARDERS: dict[str, tuple[str, str, str, str]] = {
    "python": (
        "src/fwd.py",
        src("def as_dict(mapping):", "    return dict(mapping)"),
        src(
            "import re",
            "PATTERN = re.compile('x')",
            "",
            "def matches(text):",
            "    return PATTERN.match(text)",
        ),
        src("from .helpers import helper", "", "def wrap(value):", "    return helper(value)"),
    ),
    "typescript": (
        "src/fwd.ts",
        src("export function toNumber(value: string): number {", "  return Number(value);", "}"),
        src(
            "const PATTERN = /x/;",
            "",
            "export function matches(text: string): boolean {",
            "  return PATTERN.test(text);",
            "}",
        ),
        src(
            "import { helper } from './helpers';",
            "",
            "export function wrap(value: number): number {",
            "  return helper(value);",
            "}",
        ),
    ),
    "tsx": (
        "src/fwd.tsx",
        src("export function toNumber(value: string): number {", "  return Number(value);", "}"),
        src(
            "const PATTERN = /x/;",
            "",
            "export function matches(text: string): boolean {",
            "  return PATTERN.test(text);",
            "}",
        ),
        src(
            "import { helper } from './helpers';",
            "",
            "export function wrap(value: number): number {",
            "  return helper(value);",
            "}",
        ),
    ),
    "javascript": (
        "src/fwd.js",
        src("export function toNumber(value) {", "  return Number(value);", "}"),
        src(
            "const PATTERN = /x/;",
            "",
            "export function matches(text) {",
            "  return PATTERN.test(text);",
            "}",
        ),
        src(
            "import { helper } from './helpers';",
            "",
            "export function wrap(value) {",
            "  return helper(value);",
            "}",
        ),
    ),
    "rust": (
        "src/fwd.rs",
        src("fn wrap(value: i32) -> Option<i32> {", "    Some(value)", "}"),
        src("fn matches(text: &str) -> bool {", "    PATTERN.is_match(text)", "}"),
        src(
            "use crate::helpers::helper;",
            "",
            "fn wrap(value: i32) -> i32 {",
            "    helper(value)",
            "}",
        ),
    ),
    "go": (
        "src/fwd.go",
        src("package mod", "", "func Count(items []string) int {", "\treturn len(items)", "}"),
        src(
            "package mod",
            "",
            "func Matches(text string) bool {",
            "\treturn pattern.MatchString(text)",
            "}",
        ),
        src(
            "package mod",
            "",
            "func Forward(alpha int, beta int) int {",
            "\treturn impl(alpha, beta)",
            "}",
            "",
            "func impl(alpha int, beta int) int {",
            "\treturn alpha + beta",
            "}",
        ),
    ),
    "swift": (
        "src/fwd.swift",
        src("func text(value: Int) -> String {", "    return String(value)", "}"),
        src("func matches(text: String) -> Bool {", "    return pattern.contains(text)", "}"),
        src(
            "func forward(alpha: Int, beta: Int) -> Int {",
            "    return impl(alpha: alpha, beta: beta)",
            "}",
            "",
            "func impl(alpha: Int, beta: Int) -> Int {",
            "    return alpha + beta",
            "}",
        ),
    ),
    "c": (
        "src/fwd.c",
        src("#include <stdlib.h>", "", "int measure(int value) {", "    return abs(value);", "}"),
        src("int scan_text(int text) {", "    return scanner.scan(text);", "}"),
        src(
            "int forward(int alpha, int beta) {",
            "    return impl(alpha, beta);",
            "}",
            "",
            "int impl(int alpha, int beta) {",
            "    return alpha + beta;",
            "}",
        ),
    ),
    "zig": (
        "src/fwd.zig",
        src("fn root(value: f64) f64 {", "    return std.math.sqrt(value);", "}"),
        src("fn lookup(key: u32) u32 {", "    return cache.get(key);", "}"),
        src(
            "fn forward(alpha: u32, beta: u32) u32 {",
            "    return impl(alpha, beta);",
            "}",
            "",
            "fn impl(alpha: u32, beta: u32) u32 {",
            "    return alpha + beta;",
            "}",
        ),
    ),
}


def categories(hits: list[tuple[int, str]]) -> list[str]:
    return [category for _, category in hits]


class ProjectCalleeTests(unittest.TestCase):
    def test_builtin_and_receiver_forwarders_not_flagged(self) -> None:
        for language, (path, builtin, receiver, _project) in LANGUAGE_FORWARDERS.items():
            with self.subTest(language=language):
                self.assertNotIn("trampoline", categories(llm01_hits(builtin, path)))
                self.assertNotIn("trampoline", categories(llm01_hits(receiver, path)))

    def test_project_forwarder_still_flagged(self) -> None:
        for language, (path, _builtin, _receiver, project) in LANGUAGE_FORWARDERS.items():
            with self.subTest(language=language):
                self.assertEqual(categories(llm01_hits(project, path)).count("trampoline"), 1)

    def test_self_method_forwarder_flagged(self) -> None:
        source = src(
            "class Box:",
            "    def wrap(self, value):",
            "        return self.scale(value)",
            "",
            "    def scale(self, value):",
            "        return value * 2",
        )
        self.assertEqual(categories(llm01_hits(source, "src/box.py")).count("trampoline"), 1)

    def test_this_method_forwarder_flagged(self) -> None:
        source = src(
            "export class Box {",
            "  wrap(value: number): number {",
            "    return this.scale(value);",
            "  }",
            "  scale(value: number): number {",
            "    return value * 2;",
            "  }",
            "}",
        )
        self.assertEqual(categories(llm01_hits(source, "src/box.ts")).count("trampoline"), 1)

    def test_self_attribute_receiver_not_flagged(self) -> None:
        source = src(
            "class Cache:",
            "    def fetch(self, key):",
            "        return self.store.get(key)",
        )
        self.assertNotIn("trampoline", categories(llm01_hits(source, "src/cache.py")))

    def test_stdlib_import_forwarder_not_flagged(self) -> None:
        python = src(
            "from os.path import join",
            "",
            "def joined(left, right):",
            "    return join(left, right)",
        )
        rust = src(
            "use std::cmp::max;",
            "",
            "fn biggest(left: i32, right: i32) -> i32 {",
            "    max(left, right)",
            "}",
        )
        for language, source, path in (("python", python, "src/p.py"), ("rust", rust, "src/r.rs")):
            with self.subTest(language=language):
                self.assertNotIn("trampoline", categories(llm01_hits(source, path)))


class MemberCallSiteTests(unittest.TestCase):
    def test_gpui_focus_handle_trait_member_not_flagged(self) -> None:
        source = src(
            "pub struct NoteList { handle: FocusHandle }",
            "impl NoteList {",
            "    pub fn new(cx: &mut App) -> Self {",
            "        let handle = cx.focus_handle();",
            "        Self { handle }",
            "    }",
            "}",
            "impl Focusable for NoteList {",
            "    fn focus_handle(&self, _cx: &App) -> FocusHandle {",
            "        self.handle.clone()",
            "    }",
            "}",
        )
        self.assertEqual(llm01_hits(source, "src/note_list.rs"), [])

    def test_foreign_receiver_call_does_not_count(self) -> None:
        source = src(
            "struct Panel;",
            "impl Panel {",
            "    fn label(&self, name: &str) -> String { name.to_string() }",
            '    pub fn show(&self, other: &Other) -> String { other.label("x") }',
            "}",
        )
        self.assertNotIn("single-use-tiny", categories(llm01_hits(source, "src/panel.rs")))

    def test_self_receiver_call_counts(self) -> None:
        source = src(
            "struct Panel;",
            "impl Panel {",
            "    fn label(&self, name: &str) -> String { name.to_string() }",
            '    pub fn show(&self) -> String { let text = self.label("x"); text }',
            "}",
        )
        self.assertIn((3, "single-use-tiny"), llm01_hits(source, "src/panel.rs"))

    def test_swift_implicit_self_call_counts(self) -> None:
        source = src(
            "struct Panel {",
            "    private func label(_ name: String) -> String { name }",
            '    func show() -> String { let text = label("x"); return text }',
            "}",
        )
        self.assertIn((2, "single-use-tiny"), llm01_hits(source, "Sources/App/Panel.swift"))

    def test_rust_accessor_with_one_self_caller_not_flagged(self) -> None:
        source = src(
            "struct Cart { items: Vec<u32> }",
            "impl Cart {",
            "    fn is_empty(&self) -> bool { self.items.is_empty() }",
            "    pub fn title(&self) -> String {",
            '        if self.is_empty() { "e".into() } else { "p".into() }',
            "    }",
            "}",
        )
        self.assertNotIn("single-use-tiny", categories(llm01_hits(source, "src/cart.rs")))

    def test_two_line_non_accessor_helper_still_flagged(self) -> None:
        source = src(
            "struct Panel;",
            "impl Panel {",
            "    fn label(&self, name: &str) -> String { name.to_string() }",
            '    pub fn show(&self) -> String { let text = self.label("x"); text }',
            "}",
        )
        self.assertIn("single-use-tiny", categories(llm01_hits(source, "src/panel.rs")))


if __name__ == "__main__":
    unittest.main()
