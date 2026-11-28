"""CANON-03/arity calibration (Task 0.14): limit 4 (C 5), exemptions, and generic-depth 3."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation
from topdown.core.rule_levels import apply_levels

from ._oracle import NO_TIER_TAGS_TOML, check_source

ROUTER_TOML = '[thresholds]\nrequire_tier_tags = false\narity_exempt_decorators = ["router.get"]\n'
RUST_PAINT = (
    "impl Canvas {\n"
    "    fn paint(&mut self, a: A, b: B, c: C, d: D, window: &mut Window, cx: &mut App) {}\n"
    "}\n"
)
RUST_SIX_WITH_CTX = "fn f(a: A, b: B, c: C, d: D, window: W, cx: X, ctx: Y) {}\n"
RUST_TRAIT_IMPL = "impl Element for X {\n    fn layout(&self, a: A, b: B, c: C, d: D, e: E) {}\n}\n"
RUST_INHERENT_IMPL = "impl X {\n    fn layout(&self, a: A, b: B, c: C, d: D, e: E) {}\n}\n"
RUST_TAURI = "#[tauri::command]\nfn save(a: A, b: B, c: C, d: D, e: E) {}\n"
RUST_PLAIN = "fn save(a: A, b: B, c: C, d: D, e: E) {}\n"
RUST_TUPLE_GENERIC = "fn f(v: Vec<(Range<DisplayPoint>, Hsla)>) {}\n"
RUST_DEEP_GENERIC = "fn f(v: Vec<Vec<Vec<Vec<u8>>>>) {}\n"
SWIFT_OVERRIDE = (
    "class Base {\n    override func draw(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n}\n"
)
SWIFT_PLAIN = (
    "class Base {\n    func draw(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n}\n"
)
SWIFT_CONFORMANCE = (
    "extension Shape: Drawable {\n"
    "    func draw(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n"
    "}\n"
)
SWIFT_BARE_EXTENSION = (
    "extension Shape {\n    func draw(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n}\n"
)
SWIFT_INIT = "struct Point {\n    init(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n}\n"


# [L0] Arity Findings (CANON-03/arity) For One Source, Under The Given topdown.toml
def arity_of(source: str, path: str, toml: str = NO_TIER_TAGS_TOML) -> list[Violation]:
    found = check_source(source, path, toml)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "arity")]


# [L0] Generic-Depth Findings (CANON-03/generic-depth) For One Source
def depth_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path)
    return [
        entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "generic-depth")
    ]


class ArityCalibrationTests(unittest.TestCase):
    def test_four_params_ok_five_flag(self) -> None:
        four = (
            "export function f(a: number, b: number, c: number, d: number): number {\n"
            "  return a + b + c + d;\n}\n"
        )
        five = (
            "export function f(a: number, b: number, c: number, d: number, e: number): number {\n"
            "  return a + b + c + d + e;\n}\n"
        )
        self.assertEqual(arity_of(four, "four.ts"), [])
        self.assertEqual([entry.line for entry in arity_of(five, "five.ts")], [1])

    def test_python_keyword_form(self) -> None:
        keyword = "def f(a, b, c, d, *, e, f):\n    return a\n"
        five = "def f(a, b, c, d, e):\n    return a\n"
        self.assertEqual(arity_of(keyword, "keyword.py"), [])
        self.assertEqual([entry.line for entry in arity_of(five, "five.py")], [1])

    def test_python_receiver_is_free(self) -> None:
        method = "class K:\n    def m(self, a, b, c, d):\n        return a\n"
        self.assertEqual(arity_of(method, "method.py"), [])

    def test_receiver_and_ambient_free(self) -> None:
        self.assertEqual(arity_of(RUST_PAINT, "canvas.rs"), [])

    def test_third_ambient_param_costs(self) -> None:
        self.assertEqual([entry.line for entry in arity_of(RUST_SIX_WITH_CTX, "ctx.rs")], [1])

    def test_trait_impl_exempt(self) -> None:
        self.assertEqual(arity_of(RUST_TRAIT_IMPL, "trait.rs"), [])
        self.assertEqual([entry.line for entry in arity_of(RUST_INHERENT_IMPL, "inherent.rs")], [2])

    def test_swift_override_exempt(self) -> None:
        self.assertEqual(arity_of(SWIFT_OVERRIDE, "Base.swift"), [])
        self.assertEqual([entry.line for entry in arity_of(SWIFT_PLAIN, "Plain.swift")], [2])

    def test_swift_conformance_extension_exempt(self) -> None:
        self.assertEqual(arity_of(SWIFT_CONFORMANCE, "Shape.swift"), [])
        bare = arity_of(SWIFT_BARE_EXTENSION, "ShapeBare.swift")
        self.assertEqual([entry.line for entry in bare], [2])

    def test_swift_initializer_is_review_candidate_and_warns(self) -> None:
        found = arity_of(SWIFT_INIT, "Point.swift")
        self.assertEqual(
            [(entry.line, entry.confidence) for entry in found], [(2, "review-candidate")]
        )
        self.assertEqual([entry.level for entry in apply_levels(found, {})], ["warn"])

    def test_arity_over_max_is_block(self) -> None:
        found = arity_of("def f(a, b, c, d, e):\n    return a\n", "big.py")
        self.assertEqual(
            [(entry.confidence, entry.level) for entry in found], [("structural", "block")]
        )
        self.assertEqual([entry.level for entry in apply_levels(found, {})], ["block"])

    def test_tauri_command_exempt(self) -> None:
        self.assertEqual(arity_of(RUST_TAURI, "tauri.rs"), [])
        self.assertEqual([entry.line for entry in arity_of(RUST_PLAIN, "plain.rs")], [1])

    def test_custom_decorator_list(self) -> None:
        routed = '@router.get("/items")\ndef items(a, b, c, d, e):\n    return a\n'
        typer_app = "@app.command()\ndef run(a, b, c, d, e):\n    return a\n"
        self.assertEqual(arity_of(routed, "routes.py", ROUTER_TOML), [])
        self.assertEqual([entry.line for entry in arity_of(typer_app, "cli.py", ROUTER_TOML)], [2])

    def test_decorator_suffix_match_and_unlisted_does_not(self) -> None:
        registered = "@COMMANDS.command(name='x')\ndef run(a, b, c, d, e):\n    return a\n"
        typer_app = "@app.command()\ndef run(a, b, c, d, e):\n    return a\n"
        memoized = "@cache.memoize\ndef run(a, b, c, d, e):\n    return a\n"
        self.assertEqual(arity_of(registered, "registry.py"), [])
        self.assertEqual(arity_of(typer_app, "cli.py"), [])
        self.assertEqual([entry.line for entry in arity_of(memoized, "memo.py")], [2])

    def test_generic_depth_3_ok(self) -> None:
        self.assertEqual(depth_of(RUST_TUPLE_GENERIC, "tuple.rs"), [])
        self.assertEqual([entry.line for entry in depth_of(RUST_DEEP_GENERIC, "deep.rs")], [1])


if __name__ == "__main__":
    unittest.main()
