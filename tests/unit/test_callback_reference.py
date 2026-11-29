"""Role CALLBACK_REFERENCE: a function whose name is used as a value in its file is imposed.

Each grammar gets an exempt case (the name is used as an argument, table entry, field, or
assignment) and a still-flagged case (the same function is only called). Arity is the probe.
"""

from __future__ import annotations

import unittest

from ._oracle import check_source

ZIG_REFERENCED = (
    "fn handle(a: u8, b: u8, c: u8, d: u8, e: u8) void {}\n"
    "pub fn main() void {\n"
    '    bind("key", &handle);\n'
    "}\n"
)
ZIG_CALLED = (
    "fn handle(a: u8, b: u8, c: u8, d: u8, e: u8) void {}\n"
    "pub fn main() void {\n"
    "    handle(1, 2, 3, 4, 5);\n"
    "}\n"
)
ZIG_FIELD_VALUE = (
    "fn drawA(a: u8, b: u8, c: u8, d: u8, e: u8) void {}\nconst table = .{ .draw = drawA };\n"
)
TS_REFERENCED = (
    "function drawA(a: number, b: number, c: number, d: number, e: number): void {}\n"
    "const table = { draw: drawA };\n"
)
TS_CALLED = (
    "function drawB(a: number, b: number, c: number, d: number, e: number): void {}\n"
    "drawB(1, 2, 3, 4, 5);\n"
)
TS_MEMBER_ARGUMENT = (
    "class Panel {\n"
    "  onClick(a: number, b: number, c: number, d: number, e: number): void {}\n"
    "  mount(): void {\n"
    "    register(this.onClick);\n"
    "  }\n"
    "}\n"
)
PY_KEYWORD_VALUE = "def handler(a, b, c, d, e):\n    return a\n\nregister(callback=handler)\n"
PY_NESTED_TABLE = "def handler(a, b, c, d, e):\n    return a\n\nTABLE = {'x': (1, [handler])}\n"
PY_PARAMETER_DEFAULT = (
    "def handler(a, b, c, d, e):\n    return a\n\ndef use(callback=handler):\n    return callback\n"
)
PY_FIELD_DEFAULT = (
    "def handler(a, b, c, d, e):\n    return a\n\nclass Slot:\n    action: object = handler\n"
)
PY_BARE_ASSIGNMENT = "def handler(a, b, c, d, e):\n    return a\n\n_keep = handler\n"
PY_CALLED = "def handler(a, b, c, d, e):\n    return a\n\nhandler(1, 2, 3, 4, 5)\n"
GO_REFERENCED = (
    "package x\n"
    "\n"
    "func drawA(a, b, c, d, e int) {}\n"
    "\n"
    'var table = map[string]func(int, int, int, int, int){"a": drawA}\n'
)
GO_CALLED = (
    "package x\n\nfunc drawB(a, b, c, d, e int) {}\n\nfunc use() {\n\tdrawB(1, 2, 3, 4, 5)\n}\n"
)
C_REFERENCED = (
    "struct ops { void (*draw)(int, int, int, int, int, int); };\n"
    "void draw_a(int a, int b, int c, int d, int e, int f) {}\n"
    "struct ops table = { .draw = draw_a };\n"
)
C_CALLED = (
    "void draw_b(int a, int b, int c, int d, int e, int f) {}\n"
    "void use(void) { draw_b(1, 2, 3, 4, 5, 6); }\n"
)
RUST_REFERENCED = (
    "fn draw_a(a: A, b: B, c: C, d: D, e: E) {}\n"
    "fn build() -> Table {\n"
    "    Table { draw: draw_a }\n"
    "}\n"
)
RUST_CALLED = (
    "fn draw_b(a: A, b: B, c: C, d: D, e: E) {}\nfn run() {\n    draw_b(a, b, c, d, e);\n}\n"
)


# [L0] Arity Finding Lines For One Source (The Probe For Every Callback Case)
def arity_lines(source: str, path: str) -> list[int]:
    found = check_source(source, path)
    return [entry.line for entry in found if (entry.rule, entry.category) == ("CANON-03", "arity")]


class CallbackReferenceTests(unittest.TestCase):
    def test_zig_address_of_argument_exempt_and_call_only_flagged(self) -> None:
        self.assertEqual(arity_lines(ZIG_REFERENCED, "ref.zig"), [])
        self.assertEqual(arity_lines(ZIG_CALLED, "call.zig"), [1])

    def test_zig_initializer_field_value_exempt(self) -> None:
        self.assertEqual(arity_lines(ZIG_FIELD_VALUE, "table.zig"), [])

    def test_typescript_object_value_exempt_and_call_only_flagged(self) -> None:
        self.assertEqual(arity_lines(TS_REFERENCED, "table.ts"), [])
        self.assertEqual(arity_lines(TS_CALLED, "call.ts"), [1])

    def test_typescript_member_passed_as_argument_exempt_and_unpassed_flagged(self) -> None:
        self.assertEqual(arity_lines(TS_MEMBER_ARGUMENT, "panel.ts"), [])
        unpassed = TS_MEMBER_ARGUMENT.replace("register(this.onClick);", "")
        self.assertEqual(arity_lines(unpassed, "panel.ts"), [2])

    def test_python_keyword_argument_exempt_and_call_only_flagged(self) -> None:
        self.assertEqual(arity_lines(PY_KEYWORD_VALUE, "reg.py"), [])
        self.assertEqual(arity_lines(PY_CALLED, "call.py"), [1])

    def test_python_nested_literal_element_exempt(self) -> None:
        self.assertEqual(arity_lines(PY_NESTED_TABLE, "table.py"), [])

    def test_python_parameter_and_typed_field_default_exempt(self) -> None:
        self.assertEqual(arity_lines(PY_PARAMETER_DEFAULT, "param.py"), [])
        self.assertEqual(arity_lines(PY_FIELD_DEFAULT, "field.py"), [])

    def test_python_bare_assignment_stays_flagged(self) -> None:
        self.assertEqual(arity_lines(PY_BARE_ASSIGNMENT, "bare.py"), [1])

    def test_go_literal_element_exempt_and_call_only_flagged(self) -> None:
        self.assertEqual(arity_lines(GO_REFERENCED, "table.go"), [])
        self.assertEqual(arity_lines(GO_CALLED, "call.go"), [3])

    def test_c_initializer_pair_exempt_and_call_only_flagged(self) -> None:
        self.assertEqual(arity_lines(C_REFERENCED, "table.c"), [])
        self.assertEqual(arity_lines(C_CALLED, "call.c"), [1])

    def test_rust_field_initializer_exempt_and_call_only_flagged(self) -> None:
        self.assertEqual(arity_lines(RUST_REFERENCED, "table.rs"), [])
        self.assertEqual(arity_lines(RUST_CALLED, "call.rs"), [1])


if __name__ == "__main__":
    unittest.main()
