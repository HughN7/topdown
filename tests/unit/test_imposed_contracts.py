"""Role IMPOSED_SIGNATURE contract forms: framework, linker, ABI and same-file base fix a signature.

Each form gets an exempt case and a still-flagged case. Escape-bag and arity are the probes.
"""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import check_source

SWIFT_OBJC_METHOD = "final class Picker {\n    @objc func pick(payload: [String: Any]) {}\n}\n"
SWIFT_PLAIN_METHOD = "final class Picker {\n    func pick(payload: [String: Any]) {}\n}\n"
SWIFT_FRAMEWORK_SUBCLASS = (
    "class Coordinator: NSObject, UIImagePickerControllerDelegate {\n"
    "    func pick(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_NESTED_FRAMEWORK_SUBCLASS = (
    "extension StatusEditor {\n"
    "  struct Picker: UIViewControllerRepresentable {\n"
    "    class Coordinator: NSObject {\n"
    "      func pick(payload: [String: Any]) {}\n"
    "    }\n"
    "  }\n"
    "}\n"
)
SWIFT_OTHER_SUPERCLASS = (
    "class Coordinator: BaseCoordinator {\n    func pick(payload: [String: Any]) {}\n}\n"
)
SWIFT_PREFIX_LOOKALIKE = "class Mixer: AVoidable {\n    func pick(payload: [String: Any]) {}\n}\n"
GO_LINKNAME_WITH_DOC = (
    "package x\n\n"
    "// transport is documented.\n"
    "//\n"
    "//go:linkname transport net/http.transport\n"
    "func transport(t *T) any {\n"
    "\treturn t\n"
    "}\n"
)
GO_PLAIN_COMMENT = (
    "package x\n\n// transport is documented.\nfunc transport(t *T) any {\n\treturn t\n}\n"
)
ZIG_EXPORT_FN = (
    "export fn handle(first: u8, second: u8, third: u8, fourth: u8, fifth: u8) void {}\n"
)
ZIG_CALLCONV_FN = (
    "pub fn handle(first: u8, second: u8, third: u8, fourth: u8, fifth: u8) "
    "callconv(lib.calling_conv) void {}\n"
)
ZIG_PLAIN_FN = "pub fn handle(first: u8, second: u8, third: u8, fourth: u8, fifth: u8) void {}\n"
PY_SAME_FILE_OVERRIDE = (
    "from typing import Any\n"
    "class Base:\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 1\n"
    "class Impl(Base):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_TRANSITIVE_OVERRIDE = (
    "from typing import Any\n"
    "class Root:\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 1\n"
    "class Middle(Root):\n"
    "    pass\n"
    "class Leaf(Middle):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_OVERRIDE_OTHER_NAME = (
    "from typing import Any\n"
    "class Base:\n"
    "    def fetch(self, key: Any) -> int:\n"
    "        return 1\n"
    "class Impl(Base):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_OVERRIDE_IMPORTED_BASE = (
    "from typing import Any\n"
    "from asyncio import base_events\n"
    "class Impl(base_events.BaseEventLoop):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_ABSTRACT_STUB = (
    "from typing import Any\n"
    "class Store:\n"
    "    def load(self, key: Any) -> int:\n"
    '        """Load one value."""\n'
    "        raise NotImplementedError\n"
)
PY_STUB_WITH_OTHER_STATEMENT = (
    "from typing import Any\n"
    "class Store:\n"
    "    def load(self, key: Any) -> int:\n"
    "        log(key)\n"
    "        raise NotImplementedError\n"
)
PY_STUB_OTHER_EXCEPTION = (
    "from typing import Any\n"
    "class Store:\n"
    "    def load(self, key: Any) -> int:\n"
    "        raise ValueError('no')\n"
)
PY_FREE_STUB = "from typing import Any\ndef load(key: Any) -> int:\n    raise NotImplementedError\n"


# [L0] Escape-Bag Findings (CANON-03/escape-bag) For One Source
def escape_of(source: str, path: str) -> list[Violation]:
    return _findings_of(source, path, "escape-bag")


# [L0] Arity Findings (CANON-03/arity) For One Source
def arity_of(source: str, path: str) -> list[Violation]:
    return _findings_of(source, path, "arity")


# [L1] CANON-03 Findings Of One Category For One Source
def _findings_of(source: str, path: str, category: str) -> list[Violation]:
    found = check_source(source, path)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", category)]


def lines_of(found: list[Violation]) -> list[int]:
    return [entry.line for entry in found]


class SwiftContractTests(unittest.TestCase):
    def test_objc_method_exempt_and_plain_method_still_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_OBJC_METHOD, "Picker.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_PLAIN_METHOD, "Picker.swift")), [2])

    def test_framework_superclass_method_exempt_and_other_superclass_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_FRAMEWORK_SUBCLASS, "Coordinator.swift"), [])
        self.assertEqual(escape_of(SWIFT_NESTED_FRAMEWORK_SUBCLASS, "Picker.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_OTHER_SUPERCLASS, "Coordinator.swift")), [2])

    def test_framework_prefix_needs_an_uppercase_boundary(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_PREFIX_LOOKALIKE, "Mixer.swift")), [2])


class GoLinknameTests(unittest.TestCase):
    def test_linkname_directive_above_doc_comment_exempt_and_plain_comment_flagged(self) -> None:
        self.assertEqual(escape_of(GO_LINKNAME_WITH_DOC, "transport.go"), [])
        self.assertEqual(lines_of(escape_of(GO_PLAIN_COMMENT, "transport.go")), [4])


class ZigAbiTests(unittest.TestCase):
    def test_export_fn_exempt_and_plain_fn_still_counts(self) -> None:
        self.assertEqual(arity_of(ZIG_EXPORT_FN, "handle.zig"), [])
        self.assertEqual(lines_of(arity_of(ZIG_PLAIN_FN, "handle.zig")), [1])

    def test_explicit_callconv_clause_exempt(self) -> None:
        # Ghostty spells its C ABI as callconv(lib.calling_conv); any explicit clause is the ABI.
        self.assertEqual(arity_of(ZIG_CALLCONV_FN, "handle.zig"), [])


class PythonContractTests(unittest.TestCase):
    def test_override_of_same_file_base_exempt_and_base_itself_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_SAME_FILE_OVERRIDE, "store.py")), [3])

    def test_override_resolves_through_same_file_bases(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_TRANSITIVE_OVERRIDE, "store.py")), [3])

    def test_override_of_a_different_method_name_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_OVERRIDE_OTHER_NAME, "store.py")), [3, 6])

    def test_base_imported_from_another_module_is_not_resolved(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_OVERRIDE_IMPORTED_BASE, "store.py")), [4])

    def test_abstract_stub_method_exempt_and_other_bodies_still_flagged(self) -> None:
        self.assertEqual(escape_of(PY_ABSTRACT_STUB, "store.py"), [])
        self.assertEqual(lines_of(escape_of(PY_STUB_WITH_OTHER_STATEMENT, "store.py")), [3])
        self.assertEqual(lines_of(escape_of(PY_STUB_OTHER_EXCEPTION, "store.py")), [3])

    def test_free_function_that_raises_not_implemented_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_FREE_STUB, "load.py")), [2])


if __name__ == "__main__":
    unittest.main()
