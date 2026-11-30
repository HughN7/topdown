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
SWIFT_STORES = "".join(f"        self.f{index} = f{index}\n" for index in range(1, 8))
SWIFT_UNLABELED_STORES = "".join(f"        self.{name} = {name}\n" for name in "abcde")
ZIG_EXTERN = 'pub extern "c" fn ReadFile(a: c_int, b: c_int, c: c_int, d: c_int, e: c_int) c_int;\n'
ZIG_EXTERN_BARE = "extern fn UCKeyTranslate(a: u8, b: u8, c: u8, d: u8, e: u8) void;\n"
ZIG_LOCAL = "fn local(a: u8, b: u8, c: u8, d: u8, e: u8) void {}\n"
C_PROTOTYPES = (
    "int external_api(int a, int b, int c, int d, int e, int f);\n"
    "extern int other_api(int a, int b, int c, int d, int e, int f);\n"
)
C_DEFINED = "int local_fn(int a, int b, int c, int d, int e, int f) { return a; }\n"
RUST_EXTERN_BLOCK = 'extern "C" {\n    fn ffi_call(a: A, b: B, c: C, d: D, e: E);\n}\n'
RUST_EXTERN_DEFINITION = 'extern "C" fn callback(a: A, b: B, c: C, d: D, e: E) {}\n'
RUST_PLAIN_DEFINITION = "fn callback(a: A, b: B, c: C, d: D, e: E) {}\n"
TS_IMPLEMENTS = (
    "class Canvas implements Drawable {\n"
    "  draw(a: number, b: number, c: number, d: number, e: number): void {}\n}\n"
)
TS_EXTENDS_IMPLEMENTS = (
    "class Both extends Base implements Drawable, Other {\n"
    "  draw(a: number, b: number, c: number, d: number, e: number): void {}\n}\n"
)
TS_ABSTRACT_IMPLEMENTS = (
    "abstract class Canvas implements Drawable {\n"
    "  draw(a: number, b: number, c: number, d: number, e: number): void {}\n}\n"
)
TS_PLAIN = (
    "class Plain {\n  draw(a: number, b: number, c: number, d: number, e: number): void {}\n}\n"
)
TS_EXTENDS_ONLY = (
    "class Canvas extends Base {\n"
    "  draw(a: number, b: number, c: number, d: number, e: number): void {}\n}\n"
)


TS_DECLARED_IN_FILE = (
    "interface Drawable {\n"
    "  draw(a: number, b: number, c: number, d: number, e: number): void;\n"
    "}\n"
    "class Canvas implements Drawable {\n"
    "  draw(a: number, b: number, c: number, d: number, e: number): void {}\n"
    "  paint(a: number, b: number, c: number, d: number, e: number): void {}\n"
    "}\n"
)
TS_OVERRIDE_EXTENDS = (
    "class Both extends Base {\n"
    "  override draw(a: number, b: number, c: number, d: number, e: number): void {}\n}\n"
)
SWIFT_DECLARED_PROTOCOL = (
    "protocol Drawable {\n"
    "    func draw(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int)\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func draw(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n"
    "    func paint(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {}\n"
    "}\n"
)
ZIG_EXTERN_WITH_BODY = (
    "extern fn withBody(a: u8, b: u8, c: u8, d: u8, e: u8) void {\n    _ = a;\n}\n"
)
SWIFT_STATIC_STORE = (
    "struct P {\n"
    "    static var a: Int\n"
    "    var b: Int\n"
    "    var c: Int\n"
    "    var d: Int\n"
    "    var e: Int\n"
    "    init(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {\n"
    "        self.a = a\n"
    "        self.b = b\n"
    "        self.c = c\n"
    "        self.d = d\n"
    "        self.e = e\n"
    "    }\n"
    "}\n"
)


# [L0] Arity Findings (CANON-03/arity) For One Source, Under The Given topdown.toml
def arity_of(source: str, path: str, toml: str = NO_TIER_TAGS_TOML) -> list[Violation]:
    found = check_source(source, path, toml)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "arity")]


# [L0] Findings That Block: A Guessed Imposition Demotes Its Findings To Warn
def blocking(found: list[Violation]) -> list[Violation]:
    return [entry for entry in found if entry.level == "block"]


# [L0] Generic-Depth Findings (CANON-03/generic-depth) For One Source
def depth_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path)
    return [
        entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "generic-depth")
    ]


# [L0] Seven-Field Swift Struct Whose Memberwise-Style Initializer Body Is The Given Statements
def swift_client(body: str, *, relabel: bool = False, seventh: str = "    var f7: Int\n") -> str:
    fields = "".join(f"    var f{index}: Int\n" for index in range(1, 7)) + seventh
    labels = [f"label{index} " if relabel else "" for index in range(1, 8)]
    args = ", ".join(f"{label}f{index}: Int" for index, label in enumerate(labels, start=1))
    return f"struct Client {{\n{fields}    init({args}) {{\n{body}    }}\n}}\n"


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
        self.assertEqual(blocking(arity_of(SWIFT_CONFORMANCE, "Shape.swift")), [])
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

    def test_swift_memberwise_init_exempt_when_it_only_stores_each_parameter(self) -> None:
        self.assertEqual(arity_of(swift_client(SWIFT_STORES), "Client.swift"), [])
        self.assertEqual(arity_of(swift_client(SWIFT_STORES, relabel=True), "Relabel.swift"), [])
        commented = "        // stores every field\n" + SWIFT_STORES
        self.assertEqual(arity_of(swift_client(commented), "Commented.swift"), [])

    def test_swift_init_doing_more_than_storing_still_counts(self) -> None:
        cases = {
            "extra call": swift_client(SWIFT_STORES + "        print(f1)\n"),
            "missing store": swift_client(SWIFT_STORES.replace("        self.f7 = f7\n", "")),
            "transformed store": swift_client(SWIFT_STORES.replace("= f7\n", "= f7 + 1\n")),
            "computed property": swift_client(SWIFT_STORES, seventh="    var f7: Int { 1 }\n"),
        }
        for label, source in cases.items():
            with self.subTest(label):
                self.assertEqual([entry.line for entry in arity_of(source, "Client.swift")], [9])

    def test_swift_unlabeled_memberwise_init_exempt_and_extra_statement_counts(self) -> None:
        fields = "".join(f"    var {name}: Int\n" for name in "abcde")
        header = "    init(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) {\n"
        exempt = f"struct P {{\n{fields}{header}{SWIFT_UNLABELED_STORES}    }}\n}}\n"
        flagged = (
            f"struct P {{\n{fields}{header}{SWIFT_UNLABELED_STORES}        print(a)\n    }}\n}}\n"
        )
        self.assertEqual(arity_of(exempt, "P.swift"), [])
        self.assertEqual([entry.line for entry in arity_of(flagged, "P.swift")], [7])

    def test_zig_extern_fn_exempt_and_local_fn_still_counts(self) -> None:
        self.assertEqual(arity_of(ZIG_EXTERN, "ffi.zig"), [])
        self.assertEqual(arity_of(ZIG_EXTERN_BARE, "bare.zig"), [])
        self.assertEqual([entry.line for entry in arity_of(ZIG_LOCAL, "local.zig")], [1])

    def test_c_prototypes_not_flagged_and_defined_function_still_counts(self) -> None:
        self.assertEqual(arity_of(C_PROTOTYPES, "api.h"), [])
        self.assertEqual([entry.line for entry in arity_of(C_PROTOTYPES + C_DEFINED, "api.c")], [3])

    def test_rust_extern_block_items_and_extern_c_definitions_exempt_plain_fn_counts(self) -> None:
        # An `extern "C" fn` is the C ABI's signature (IMPOSED_SIGNATURE, like Zig `export`), so it
        # is exempt now; a plain Rust fn with the same parameters still counts.
        self.assertEqual(arity_of(RUST_EXTERN_BLOCK, "ffi.rs"), [])
        self.assertEqual(arity_of(RUST_EXTERN_DEFINITION, "callback.rs"), [])
        found = arity_of(RUST_PLAIN_DEFINITION, "callback.rs")
        self.assertEqual([entry.line for entry in found], [1])

    def test_ts_class_implementing_interface_exempt_and_plain_class_counts(self) -> None:
        self.assertEqual(blocking(arity_of(TS_IMPLEMENTS, "canvas.ts")), [])
        self.assertEqual(blocking(arity_of(TS_IMPLEMENTS, "canvas.tsx")), [])
        self.assertEqual(blocking(arity_of(TS_EXTENDS_IMPLEMENTS, "both.ts")), [])
        self.assertEqual(blocking(arity_of(TS_ABSTRACT_IMPLEMENTS, "abstract.ts")), [])
        self.assertEqual([entry.line for entry in arity_of(TS_PLAIN, "plain.ts")], [2])
        self.assertEqual([entry.line for entry in arity_of(TS_EXTENDS_ONLY, "canvas.ts")], [2])

    def test_ts_interface_declared_members_exempt_and_undeclared_member_counts(self) -> None:
        self.assertEqual([entry.line for entry in arity_of(TS_DECLARED_IN_FILE, "canvas.ts")], [6])

    def test_ts_override_member_exempt(self) -> None:
        self.assertEqual(arity_of(TS_OVERRIDE_EXTENDS, "both.ts"), [])

    def test_swift_protocol_requirement_judged_and_implementation_exempt(self) -> None:
        # F3: the requirement (line 2) is where the signature is chosen, so it is judged; the
        # imposed implementation (line 5) stays exempt; the plain method (line 6) counts as before.
        found = arity_of(SWIFT_DECLARED_PROTOCOL, "Shape.swift")
        self.assertEqual([entry.line for entry in found], [2, 6])

    def test_zig_extern_with_body_is_not_exempt(self) -> None:
        found = arity_of(ZIG_EXTERN_WITH_BODY, "body.zig")
        self.assertEqual([entry.line for entry in found], [1])

    def test_swift_static_property_is_not_a_stored_field(self) -> None:
        self.assertEqual([entry.line for entry in arity_of(SWIFT_STATIC_STORE, "P.swift")], [7])
        instance = SWIFT_STATIC_STORE.replace("static var a", "var a")
        self.assertEqual(arity_of(instance, "P.swift"), [])

    def test_generic_depth_3_ok(self) -> None:
        self.assertEqual(depth_of(RUST_TUPLE_GENERIC, "tuple.rs"), [])
        self.assertEqual([entry.line for entry in depth_of(RUST_DEEP_GENERIC, "deep.rs")], [1])

    def test_python_keyword_only_params_count_toward_neither_limit(self) -> None:
        options = ", ".join(f"option_{index}=None" for index in range(1, 9))
        dump_like = f"def dump(obj, fp, *, {options}):\n    return obj\n"
        constructor = (
            f"class Encoder:\n    def __init__(self, *, {options}):\n        return None\n"
        )
        self.assertEqual(arity_of(dump_like, "encoder_dump.py"), [])
        self.assertEqual(arity_of(constructor, "encoder.py"), [])

    def test_python_positional_past_limit_with_keyword_only_still_flags_once(self) -> None:
        source = (
            "def run(first, second, third, fourth, fifth, *, sixth, seventh):\n    return first\n"
        )
        self.assertEqual([entry.line for entry in arity_of(source, "run.py")], [1])

    def test_python_positional_over_both_limits_reports_once(self) -> None:
        source = "def run(first, second, third, fourth, fifth, sixth, seventh):\n    return first\n"
        self.assertEqual([entry.line for entry in arity_of(source, "run.py")], [1])

    def test_swift_positional_and_total_over_limits_report_once(self) -> None:
        source = (
            "func run(_ one: Int, _ two: Int, _ three: Int, _ four: Int, _ five: Int, "
            "six: Int, seven: Int, eight: Int) {}\n"
        )
        self.assertEqual([entry.line for entry in arity_of(source, "run.swift")], [1])


if __name__ == "__main__":
    unittest.main()
