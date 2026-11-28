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


if __name__ == "__main__":
    unittest.main()
