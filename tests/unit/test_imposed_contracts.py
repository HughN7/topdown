"""Role IMPOSED_SIGNATURE contract forms: framework, linker, ABI and same-file base fix a signature.

Each form gets an exempt case and a still-flagged case. Escape-bag and arity are the probes.
"""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import check_source

SWIFT_OBJC_METHOD = "final class Picker {\n    @objc func pick(payload: [String: Any]) {}\n}\n"
SWIFT_PLAIN_METHOD = "final class Picker {\n    func pick(payload: [String: Any]) {}\n}\n"
SWIFT_IBACTION = "final class Panel {\n    @IBAction func tapped(_ sender: Any?) {}\n}\n"
SWIFT_IBACTION_PLAIN = "final class Panel {\n    func tapped(_ sender: Any?) {}\n}\n"
SWIFT_IBSEGUEACTION = "final class Panel {\n    @IBSegueAction func show(_ sender: Any?) {}\n}\n"
SWIFT_MAINACTOR_METHOD = "final class Panel {\n    @MainActor func tapped(_ sender: Any?) {}\n}\n"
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
SWIFT_EXTENSION_OF_FRAMEWORK_SUBCLASS = (
    "final class Cmd: NSScriptCommand {\n}\n"
    "extension Cmd {\n    static func parse(payload: [String: Any]?) {}\n}\n"
)
SWIFT_EXTENSION_OF_OTHER_CLASS = (
    "final class Cmd: BaseCommand {\n}\n"
    "extension Cmd {\n    static func parse(payload: [String: Any]?) {}\n}\n"
)
SWIFT_EXTENSION_UNRESOLVED = (
    "extension Cmd {\n    static func parse(payload: [String: Any]?) {}\n}\n"
)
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


# [L0] Findings That Block (Level Block): A Guessed Imposition Demotes Its Findings To Warn
def blocking(found: list[Violation]) -> list[Violation]:
    return [entry for entry in found if entry.level == "block"]


class SwiftContractTests(unittest.TestCase):
    def test_objc_method_exempt_and_plain_method_still_flagged(self) -> None:
        self.assertEqual(escape_of(SWIFT_OBJC_METHOD, "Picker.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_PLAIN_METHOD, "Picker.swift")), [2])

    def test_ibaction_and_ibsegueaction_signatures_are_imposed(self) -> None:
        self.assertEqual(escape_of(SWIFT_IBACTION, "Panel.swift"), [])
        self.assertEqual(escape_of(SWIFT_IBSEGUEACTION, "Panel.swift"), [])
        self.assertEqual(lines_of(escape_of(SWIFT_IBACTION_PLAIN, "Panel.swift")), [2])

    def test_other_attributes_do_not_impose_a_signature(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_MAINACTOR_METHOD, "Panel.swift")), [2])

    def test_framework_superclass_method_exempt_and_other_superclass_flagged(self) -> None:
        self.assertEqual(blocking(escape_of(SWIFT_FRAMEWORK_SUBCLASS, "Coordinator.swift")), [])
        self.assertEqual(blocking(escape_of(SWIFT_NESTED_FRAMEWORK_SUBCLASS, "Picker.swift")), [])
        self.assertEqual(lines_of(escape_of(SWIFT_OTHER_SUPERCLASS, "Coordinator.swift")), [2])

    def test_framework_prefix_needs_an_uppercase_boundary(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_PREFIX_LOOKALIKE, "Mixer.swift")), [2])

    def test_extension_of_same_file_framework_subclass_exempt(self) -> None:
        # ScriptKeyEventCommand.swift: the class names NSScriptCommand, its extension adds `parse`.
        self.assertEqual(
            blocking(escape_of(SWIFT_EXTENSION_OF_FRAMEWORK_SUBCLASS, "Cmd.swift")), []
        )

    def test_extension_of_other_or_unresolved_class_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(SWIFT_EXTENSION_OF_OTHER_CLASS, "Cmd.swift")), [4])
        self.assertEqual(lines_of(escape_of(SWIFT_EXTENSION_UNRESOLVED, "Cmd.swift")), [2])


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


ZIG_FAMILY_OF_THREE = (
    "pub fn drawA(cp: u32, canvas: *Canvas, width: u32, height: u32, metrics: Metrics) void {}\n"
    "pub fn drawB(cp: u32, canvas: *Canvas, width: u32, height: u32, metrics: Metrics) void {}\n"
    "pub fn drawC(cp: u32, canvas: *Canvas, width: u32, height: u32, metrics: Metrics) void {}\n"
)
ZIG_TABLE = "const table = .{ .draw = drawA };\n"
ZIG_FAMILY_OF_TWO = ZIG_FAMILY_OF_THREE.splitlines(keepends=True)[1:]
ZIG_FAMILY_RENAMED_PARAM = (
    "pub fn drawA(cp: u32, canvas: *Canvas, width: u32, height: u32, metrics: Metrics) void {}\n"
    "pub fn drawB(cp: u32, canvas: *Canvas, width: u32, height: u32, metrics: Metrics) void {}\n"
    "pub fn drawC(code: u32, canvas: *Canvas, width: u32, height: u32, metrics: Metrics) void {}\n"
)
PY_FAMILY_WITH_OUTLIER = (
    "from typing import Any\n"
    "def handle_a(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_b(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_c(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_d(first: Any) -> None:\n"
    "    return None\n"
)
PY_TABLE = 'HANDLERS = {"a": handle_a}\n'
PY_FAMILY_OF_TWO = (
    "from typing import Any\n"
    "def handle_a(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_b(first: Any, second: str) -> None:\n"
    "    return None\n"
)


class SignatureFamilyTests(unittest.TestCase):
    def test_three_functions_sharing_a_parameter_list_are_a_table_and_warn(self) -> None:
        # R11: a signature family is UNRESOLVED, so its members warn instead of blocking.
        found = arity_of(ZIG_FAMILY_OF_THREE + ZIG_TABLE, "draw.zig")
        self.assertEqual(lines_of(blocking(found)), [])
        self.assertEqual(lines_of([e for e in found if e.level == "warn"]), [1, 2, 3])
        # No table evidence: three copies of one list are not a function table.
        self.assertEqual(lines_of(arity_of(ZIG_FAMILY_OF_THREE, "draw.zig")), [1, 2, 3])

    def test_two_functions_sharing_a_parameter_list_still_count(self) -> None:
        self.assertEqual(lines_of(arity_of("".join(ZIG_FAMILY_OF_TWO), "draw.zig")), [1, 2])

    def test_same_types_with_one_renamed_parameter_are_not_a_family(self) -> None:
        self.assertEqual(lines_of(arity_of(ZIG_FAMILY_RENAMED_PARAM, "draw.zig")), [1, 2, 3])

    def test_family_members_warn_and_the_outlier_still_blocks(self) -> None:
        found = escape_of(PY_FAMILY_WITH_OUTLIER + PY_TABLE, "handlers.py")
        self.assertEqual(lines_of(blocking(found)), [8])
        self.assertEqual(lines_of([e for e in found if e.level == "warn"]), [2, 4, 6])

    def test_two_python_functions_sharing_a_list_still_flag_their_any(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_FAMILY_OF_TWO, "handlers.py")), [2, 4])


RUST_PARAMS = "first: u8, second: u8, third: u8, fourth: u8, fifth: u8"
RUST_PLAIN_FN = f"pub fn handle({RUST_PARAMS}) {{}}\n"
RUST_EXTERN_C_FN = f'pub extern "C" fn handle({RUST_PARAMS}) {{}}\n'
RUST_BARE_EXTERN_FN = f"pub extern fn handle({RUST_PARAMS}) {{}}\n"
RUST_NO_MANGLE_FN = f"/// Called from C.\n#[no_mangle]\npub fn handle({RUST_PARAMS}) {{}}\n"
RUST_UNSAFE_NO_MANGLE_FN = f"#[unsafe(no_mangle)]\npub fn handle({RUST_PARAMS}) {{}}\n"
RUST_OTHER_ATTRIBUTE_FN = f"#[inline]\npub fn handle({RUST_PARAMS}) {{}}\n"
TS_SAME_FILE_OVERRIDE = (
    "class Base {\n"
    "  load(key: any): number {\n"
    "    return 1;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  load(key: any): number {\n"
    "    return 2;\n"
    "  }\n"
    "}\n"
)
TS_WIDENED_OVERRIDE = (
    "class Base {\n"
    "  load(key: number): number {\n"
    "    return 1;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  load(key: number, extra: any): number {\n"
    "    return 2;\n"
    "  }\n"
    "}\n"
)
TS_IMPORTED_BASE = (
    "import { Base } from './base';\n"
    "class Impl extends Base {\n"
    "  load(key: any): number {\n"
    "    return 2;\n"
    "  }\n"
    "}\n"
)
TS_CONSTRUCTOR_OVERRIDE = (
    "class Base {\n"
    "  constructor(key: number) {\n"
    "    this.key = key;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  constructor(key: any) {\n"
    "    super(key);\n"
    "  }\n"
    "}\n"
)
JS_SAME_FILE_OVERRIDE = (
    "class Base {\n"
    "  run(a, b, c, d, e, f, g) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  run(a, b, c, d, e, f, g) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
)
JS_WIDENED_OVERRIDE = (
    "class Base {\n"
    "  run(a, b, c, d, e, f, g) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  run(a, b, c, d, e, f, g, h) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
)
PY_DUNDER_EQ = "from typing import Any\nclass Vector:\n    def __eq__(self, other: Any) -> bool:\n        return True\n"  # noqa: E501
PY_PLAIN_ANY = "from typing import Any\nclass Vector:\n    def scale(self, other: Any) -> bool:\n        return True\n"  # noqa: E501
PY_INIT_ANY = "from typing import Any\nclass Vector:\n    def __init__(self, payload: Any) -> None:\n        self.payload = payload\n"  # noqa: E501
PY_FREE_DUNDER = "from typing import Any\ndef __eq__(other: Any) -> bool:\n    return True\n"


class RustCAbiTests(unittest.TestCase):
    def test_extern_c_and_no_mangle_functions_are_exempt(self) -> None:
        for source in (RUST_EXTERN_C_FN, RUST_BARE_EXTERN_FN, RUST_NO_MANGLE_FN):
            with self.subTest(source=source):
                self.assertEqual(arity_of(source, "handle.rs"), [])
        self.assertEqual(arity_of(RUST_UNSAFE_NO_MANGLE_FN, "handle.rs"), [])

    def test_plain_and_other_attribute_functions_still_flagged(self) -> None:
        self.assertEqual(lines_of(arity_of(RUST_PLAIN_FN, "handle.rs")), [1])
        self.assertEqual(lines_of(arity_of(RUST_OTHER_ATTRIBUTE_FN, "handle.rs")), [2])


class SameFileBaseOverrideTests(unittest.TestCase):
    def test_typescript_and_tsx_override_exempt_and_base_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_SAME_FILE_OVERRIDE, "store.ts")), [2])
        self.assertEqual(lines_of(escape_of(TS_SAME_FILE_OVERRIDE, "store.tsx")), [2])

    def test_typescript_override_that_widens_its_parameters_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_WIDENED_OVERRIDE, "store.ts")), [7])

    def test_typescript_base_imported_from_another_module_is_not_resolved(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_IMPORTED_BASE, "store.ts")), [3])

    def test_typescript_constructor_is_never_an_override(self) -> None:
        self.assertEqual(lines_of(escape_of(TS_CONSTRUCTOR_OVERRIDE, "store.ts")), [7])

    def test_javascript_override_exempt_and_widened_override_still_flagged(self) -> None:
        self.assertEqual(lines_of(arity_of(JS_SAME_FILE_OVERRIDE, "store.js")), [2])
        self.assertEqual(lines_of(arity_of(JS_WIDENED_OVERRIDE, "store.js")), [2, 7])


class PythonProtocolTests(unittest.TestCase):
    def test_protocol_dunder_in_a_class_exempt(self) -> None:
        self.assertEqual(escape_of(PY_DUNDER_EQ, "vector.py"), [])

    def test_plain_method_init_and_free_dunder_still_flagged(self) -> None:
        self.assertEqual(lines_of(escape_of(PY_PLAIN_ANY, "vector.py")), [3])
        self.assertEqual(lines_of(escape_of(PY_INIT_ANY, "vector.py")), [3])
        self.assertEqual(lines_of(escape_of(PY_FREE_DUNDER, "vector.py")), [2])


if __name__ == "__main__":
    unittest.main()
