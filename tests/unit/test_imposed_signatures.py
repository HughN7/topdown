"""Role IMPOSED_SIGNATURE: supertype-dictated members are exempt from CANON-03/escape-bag."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import check_source

SWIFT_OVERRIDE = "class AppDelegate {\n    override func launch(options: [String: Any]?) {}\n}\n"
SWIFT_PLAIN_CLASS = "class AppDelegate {\n    func launch(options: [String: Any]?) {}\n}\n"
SWIFT_CONFORMANCE = "extension Shape: Drawable {\n    func draw(payload: [String: Any]) {}\n}\n"
SWIFT_BARE_EXTENSION = "extension Shape {\n    func draw(payload: [String: Any]) {}\n}\n"
SWIFT_FREE_FUNCTION = "func launch(options: [String: Any]) {}\n"
RUST_TRAIT_IMPL = (
    "impl Debuggable for Widget {\n"
    "    fn debug_state(&self, first: u8, second: u8, third: u8, fourth: u8, fifth: u8) {}\n"
    "}\n"
)
RUST_INHERENT_IMPL = (
    "impl Widget {\n"
    "    fn debug_state(&self, first: u8, second: u8, third: u8, fourth: u8, fifth: u8) {}\n"
    "}\n"
)
# serde_json::Value is a typed dynamic-data sum, not type erasure (ruling S1): never an escape bag.
RUST_SERDE_VALUE_FUNCTION = "fn debug_state(value: serde_json::Value) -> serde_json::Value {}\n"
TS_IMPLEMENTS = (
    "export interface Store {\n"
    "  load(key: string): any;\n"
    "}\n"
    "export class MemoryStore implements Store {\n"
    "  load(key: any): any {\n"
    "    return key;\n"
    "  }\n"
    "}\n"
)
TS_PLAIN_CLASS = "export class Plain {\n  load(key: any): any {\n    return key;\n  }\n}\n"
TS_FREE_FUNCTION = "export function load(key: any): void {}\n"
PY_SUBCLASS = (
    "from typing import Any\n"
    "class Impl(Base):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 1\n"
)
TS_UNDECLARED_MEMBER = (
    "export interface Store {\n"
    "  load(key: string): any;\n"
    "}\n"
    "export class Canvas implements Store {\n"
    "  load(key: any): any {\n"
    "    return key;\n"
    "  }\n"
    "  draw(x: any): void {}\n"
    "}\n"
)
TS_UNRESOLVED_SUPERTYPE = (
    "export interface Store {\n"
    "  load(key: string): any;\n"
    "}\n"
    "export class Canvas implements Store, Remote {\n"
    "  draw(x: any): void {}\n"
    "}\n"
)
TS_INHERITED_INTERFACE = (
    "interface Base {\n"
    "  load(key: string): void;\n"
    "}\n"
    "interface Store extends Base {\n"
    "  save(key: string): void;\n"
    "}\n"
    "class Canvas implements Store {\n"
    "  load(key: any): void {}\n"
    "  save(key: any): void {}\n"
    "  draw(x: any): void {}\n"
    "}\n"
)
TS_OVERRIDE = (
    "class Both extends Base {\n  override load(key: any): any {\n    return key;\n  }\n}\n"
)
TS_EXTENDS_PLAIN = "class Both extends Base {\n  load(key: any): any {\n    return key;\n  }\n}\n"
SWIFT_DECLARED_PROTOCOL = (
    "protocol Drawable {\n"
    "    func draw(payload: [String: Any])\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func draw(payload: [String: Any]) {}\n"
    "    func extra(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_INHERITED_PROTOCOL = (
    "protocol Base {\n"
    "    func load(payload: [String: Any])\n"
    "}\n"
    "protocol Drawable: Base {\n"
    "    func draw(payload: [String: Any])\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func load(payload: [String: Any]) {}\n"
    "    func draw(payload: [String: Any]) {}\n"
    # Distinct list: three identical-list functions in one file would be a SIGNATURE_FAMILY (S3).
    "    func extra(payload: [String: Any], count: Int) {}\n"
    "}\n"
)
SWIFT_UNRESOLVED_PARENT = (
    "protocol Drawable: Remote {\n"
    "    func draw(payload: [String: Any])\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func extra(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_INIT_REQUIREMENT = (
    "protocol Factory {\n"
    "    init(payload: Int)\n"
    "}\n"
    "extension Shape: Factory {\n"
    "    init(payload: [String: Any]) {}\n"
    "    func extra(payload: [String: Any]) {}\n"
    "}\n"
)


# [L0] Escape-Bag Findings (CANON-03/escape-bag) For One Source
def findings_of(source: str, path: str, category: str) -> list[Violation]:
    found = check_source(source, path)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", category)]


def escape_of(source: str, path: str) -> list[Violation]:
    return findings_of(source, path, "escape-bag")


def arity_of(source: str, path: str) -> list[Violation]:
    return findings_of(source, path, "arity")


def lines_of(found: list[Violation]) -> list[int]:
    return [entry.line for entry in found]


# [L0] Findings That Block (Level Block): A Guessed Imposition Demotes Its Findings To Warn
def blocking(found: list[Violation]) -> list[Violation]:
    return [entry for entry in found if entry.level == "block"]


class ImposedSignatureEscapeTests(unittest.TestCase):
    def test_swift_override_exempt_and_plain_method_still_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_OVERRIDE, "AppDelegate.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_PLAIN_CLASS, "Plain.swift")), [2])

    def test_swift_conformance_extension_exempt_and_bare_extension_flagged(self) -> None:
        self.assertEqual(blocking(escape_of(SWIFT_CONFORMANCE, "Shape.swift")), [])
        self.assertEqual(lines_of(escape_of(SWIFT_BARE_EXTENSION, "ShapeBare.swift")), [2])

    def test_swift_free_function_with_any_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_FREE_FUNCTION, "launch.swift")), [1])

    def test_rust_trait_impl_exempt_and_inherent_impl_flagged(self) -> None:
        # Arity is the probe: these fixtures have no `dyn Any`, so an escape-bag probe would pass.
        self.assertEqual(arity_of(RUST_TRAIT_IMPL, "widget.rs"), [])
        self.assertEqual(lines_of(arity_of(RUST_INHERENT_IMPL, "widget.rs")), [2])

    def test_rust_serde_value_signature_is_not_an_escape_bag(self) -> None:
        self.assertEqual(escape_of(RUST_SERDE_VALUE_FUNCTION, "debug.rs"), [])

    def test_typescript_implements_member_exempt_and_plain_class_flagged(self) -> None:
        self.assertEqual(escape_of(TS_IMPLEMENTS, "store.ts"), [])
        self.assertEqual(escape_of(TS_IMPLEMENTS, "store.tsx"), [])
        # The `any` parameter and the `any` return type share line 2: one finding for both.
        self.assertEqual(lines_of(escape_of(TS_PLAIN_CLASS, "plain.ts")), [2])

    def test_typescript_free_function_with_any_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_FREE_FUNCTION, "load.ts")), [1])

    def test_python_subclass_is_not_an_imposing_container(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_SUBCLASS, "impl.py")), [3])

    def test_typescript_implements_exempts_only_declared_members(self) -> None:
        # `draw` is not declared by Store, so it is checked like any other member.
        self.assertEqual(lines_of(escape_of(TS_UNDECLARED_MEMBER, "canvas.ts")), [8])

    def test_typescript_unresolved_supertype_keeps_container_exempt(self) -> None:
        # Remote is not declared in this file, so its members cannot be known: keep exempting.
        self.assertEqual(blocking(escape_of(TS_UNRESOLVED_SUPERTYPE, "canvas.ts")), [])
        self.assertEqual(lines_of(escape_of(TS_UNRESOLVED_SUPERTYPE, "canvas.ts")), [5])

    def test_typescript_interface_extends_contributes_declared_names(self) -> None:
        # load comes from Base through Store; only draw is outside the imposed names.
        self.assertEqual(lines_of(escape_of(TS_INHERITED_INTERFACE, "canvas.ts")), [10])

    def test_typescript_override_member_is_exempt_and_plain_member_is_not(self) -> None:
        self.assertEqual(escape_of(TS_OVERRIDE, "both.ts"), [])
        self.assertEqual(lines_of(escape_of(TS_EXTENDS_PLAIN, "both.ts")), [2])

    def test_swift_protocol_requirement_judged_and_implementation_exempt(self) -> None:
        # F3: the requirement (line 2) is where the signature is chosen, so it is judged; the
        # imposed implementation (line 5) stays exempt; the plain method `extra` (line 6) is judged.
        self.assertEqual(lines_of(escape_of(SWIFT_DECLARED_PROTOCOL, "Shape.swift")), [2, 6])

    def test_swift_inherited_protocol_requirements_judged_and_extra_member_counts(self) -> None:
        # F3: Base.load (2) and Drawable.draw (5) are requirements, so they are judged; the
        # implementations of both stay exempt; the undeclared `extra` (10) still counts.
        self.assertEqual(lines_of(escape_of(SWIFT_INHERITED_PROTOCOL, "Shape.swift")), [2, 5, 10])

    def test_swift_unresolved_parent_requirement_judged_extension_member_exempt(self) -> None:
        # F3: the requirement (line 2) is judged; the extension member (line 5) is still exempt
        # from blocking because its parent Remote is not declared in this file.
        blocked = blocking(escape_of(SWIFT_UNRESOLVED_PARENT, "Shape.swift"))
        self.assertEqual([entry.line for entry in blocked], [2])

    def test_swift_init_requirement_matches_by_keyword_name(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_INIT_REQUIREMENT, "Shape.swift")), [6])


GO_PRINTF_LOGGER = "package x\n\nfunc logf(r int, format string, args ...any) {}\n"
GO_NON_FORMAT_VARIADIC = "package x\n\nfunc collect(values string, args ...any) {}\n"
GO_AS_METHOD = "package x\n\ntype E struct{}\n\nfunc (e E) As(target any) bool { return true }\n"
GO_FREE_AS = "package x\n\nfunc As(target any) bool { return true }\n"
GO_OTHER_METHOD = (
    "package x\n\ntype E struct{}\n\nfunc (e E) Lookup(target any) bool { return true }\n"
)
TS_REST_FORMAT = "export function log(format: string, ...args: any[]): void {}\n"
TS_REST_NO_FORMAT = "export function collect(values: string, ...args: any[]): void {}\n"
TS_GENERIC_ARGUMENT = "export function watch(obs: IObservable<any>): void {}\n"
TS_ARRAY_OF_ANY = "export function watch(obs: any[]): void {}\n"
TS_TO_JSON_METHOD = "export class Item {\n  toJSON(): any {\n    return 1;\n  }\n}\n"
TS_FREE_TO_JSON = "export function toJSON(): any {\n  return 1;\n}\n"
TS_OTHER_METHOD = "export class Item {\n  dump(): any {\n    return 1;\n  }\n}\n"
PY_STAR_FORMAT = "def log(fmt, *args: Any):\n    return fmt\n"
PY_STAR_NO_FORMAT = "def collect(values, *args: Any):\n    return values\n"
SWIFT_DELEGATE_APPLICATION = (
    "class AppDelegate: UIResponder, UIApplicationDelegate {\n"
    "    func application(_ app: UIApplication, options: [String: Any]?) {}\n"
    "}\n"
)
SWIFT_DELEGATE_OTHER = (
    "class AppDelegate: UIResponder, UIApplicationDelegate {\n"
    "    func launch(options: [String: Any]?) {}\n"
    "}\n"
)
SWIFT_FREE_APPLICATION = "func application(_ app: UIApplication, options: [String: Any]?) {}\n"


class StdlibMandatedAndPrintfEscapeTests(unittest.TestCase):
    def test_go_printf_variadic_exempt_and_non_format_variadic_flagged(self) -> None:
        self.assertEqual(escape_of(GO_PRINTF_LOGGER, "logger.go"), [])
        self.assertEqual(lines_of(escape_of(GO_NON_FORMAT_VARIADIC, "collect.go")), [3])

    def test_go_mandated_method_exempt_and_free_function_or_other_method_flagged(self) -> None:
        self.assertEqual(escape_of(GO_AS_METHOD, "errors.go"), [])
        self.assertEqual(lines_of(escape_of(GO_FREE_AS, "free.go")), [3])
        self.assertEqual(lines_of(escape_of(GO_OTHER_METHOD, "other.go")), [5])

    def test_typescript_rest_format_exempt_and_non_format_rest_flagged(self) -> None:
        self.assertEqual(escape_of(TS_REST_FORMAT, "log.ts"), [])
        self.assertEqual(lines_of(escape_of(TS_REST_NO_FORMAT, "collect.ts")), [1])

    def test_typescript_generic_argument_any_flags_like_array_any(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_GENERIC_ARGUMENT, "watch.ts")), [1])
        self.assertEqual(lines_of(escape_of(TS_ARRAY_OF_ANY, "watch.ts")), [1])

    def test_typescript_to_json_method_exempt_and_free_or_other_flagged(self) -> None:
        self.assertEqual(escape_of(TS_TO_JSON_METHOD, "item.ts"), [])
        self.assertEqual(lines_of(escape_of(TS_FREE_TO_JSON, "free.ts")), [1])
        self.assertEqual(lines_of(escape_of(TS_OTHER_METHOD, "item.ts")), [2])

    def test_python_star_args_after_format_exempt_and_plain_star_args_flagged(self) -> None:
        self.assertEqual(escape_of(PY_STAR_FORMAT, "log.py"), [])
        self.assertEqual(lines_of(escape_of(PY_STAR_NO_FORMAT, "collect.py")), [1])

    def test_swift_application_delegate_exempt_and_free_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_DELEGATE_APPLICATION, "AppDelegate.swift"), [])
        # S2: a UIResponder subclass takes its methods' signatures from UIKit: `launch` is exempt.
        self.assertEqual(blocking(escape_of(SWIFT_DELEGATE_OTHER, "AppDelegate.swift")), [])
        self.assertEqual(lines_of(escape_of(SWIFT_FREE_APPLICATION, "launch.swift")), [1])


if __name__ == "__main__":
    unittest.main()
