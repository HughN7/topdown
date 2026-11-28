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
    "    fn debug_state(&self) -> serde_json::Value {\n"
    "        unimplemented!()\n"
    "    }\n"
    "}\n"
)
RUST_INHERENT_IMPL = (
    "impl Widget {\n"
    "    fn debug_state(&self) -> serde_json::Value {\n"
    "        unimplemented!()\n"
    "    }\n"
    "}\n"
)
RUST_FREE_FUNCTION = "fn debug_state(value: serde_json::Value) {}\n"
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
    "    func extra(payload: [String: Any]) {}\n"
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
def escape_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "escape-bag")]


def lines_of(found: list[Violation]) -> list[int]:
    return [entry.line for entry in found]


class ImposedSignatureEscapeTests(unittest.TestCase):
    def test_swift_override_exempt_and_plain_method_still_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_OVERRIDE, "AppDelegate.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_PLAIN_CLASS, "Plain.swift")), [2])

    def test_swift_conformance_extension_exempt_and_bare_extension_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_CONFORMANCE, "Shape.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_BARE_EXTENSION, "ShapeBare.swift")), [2])

    def test_swift_free_function_with_any_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_FREE_FUNCTION, "launch.swift")), [1])

    def test_rust_trait_impl_exempt_and_inherent_impl_flagged(self) -> None:
        self.assertEqual(escape_of(RUST_TRAIT_IMPL, "widget.rs"), [])
        self.assertEqual(lines_of(escape_of(RUST_INHERENT_IMPL, "widget.rs")), [2])

    def test_rust_free_function_with_serde_value_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(RUST_FREE_FUNCTION, "debug.rs")), [1])

    def test_typescript_implements_member_exempt_and_plain_class_flagged(self) -> None:
        self.assertEqual(escape_of(TS_IMPLEMENTS, "store.ts"), [])
        self.assertEqual(escape_of(TS_IMPLEMENTS, "store.tsx"), [])
        # One finding for the `any` parameter and one for the `any` return type.
        self.assertEqual(lines_of(escape_of(TS_PLAIN_CLASS, "plain.ts")), [2, 2])

    def test_typescript_free_function_with_any_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_FREE_FUNCTION, "load.ts")), [1])

    def test_python_subclass_is_not_an_imposing_container(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_SUBCLASS, "impl.py")), [3])

    def test_typescript_implements_exempts_only_declared_members(self) -> None:
        # `draw` is not declared by Store, so it is checked like any other member.
        self.assertEqual(lines_of(escape_of(TS_UNDECLARED_MEMBER, "canvas.ts")), [8])

    def test_typescript_unresolved_supertype_keeps_container_exempt(self) -> None:
        # Remote is not declared in this file, so its members cannot be known: keep exempting.
        self.assertEqual(escape_of(TS_UNRESOLVED_SUPERTYPE, "canvas.ts"), [])

    def test_typescript_interface_extends_contributes_declared_names(self) -> None:
        # load comes from Base through Store; only draw is outside the imposed names.
        self.assertEqual(lines_of(escape_of(TS_INHERITED_INTERFACE, "canvas.ts")), [10])

    def test_typescript_override_member_is_exempt_and_plain_member_is_not(self) -> None:
        self.assertEqual(escape_of(TS_OVERRIDE, "both.ts"), [])
        self.assertEqual(lines_of(escape_of(TS_EXTENDS_PLAIN, "both.ts")), [2, 2])

    def test_swift_protocol_declared_in_file_exempts_only_its_members(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_DECLARED_PROTOCOL, "Shape.swift")), [6])

    def test_swift_inherited_protocol_contributes_declared_names(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_INHERITED_PROTOCOL, "Shape.swift")), [10])

    def test_swift_unresolved_parent_protocol_keeps_extension_exempt(self) -> None:
        self.assertEqual(escape_of(SWIFT_UNRESOLVED_PARENT, "Shape.swift"), [])

    def test_swift_init_requirement_matches_by_keyword_name(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_INIT_REQUIREMENT, "Shape.swift")), [6])


if __name__ == "__main__":
    unittest.main()
