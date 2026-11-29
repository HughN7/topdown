"""LLM-03 vague-name exemptions by role (S9 and the 0.27d-2 rulings), per language.

Each fixture function holds more than 15 code lines, so the scope gate cannot exempt it: a case
is exempt only because of the role under test. The still-flagged twin of every case sits in the
same source, so a passing exemption cannot come from a detector that flags nothing.
"""

# ruff: noqa: E501
from __future__ import annotations

import unittest

from topdown.core.roles.binding_scope import type_word
from topdown.core.roles.byte_buffers import is_byte_buffer_type

from ._oracle import NO_TIER_TAGS_TOML, check_source

GO_PAD = "\t_ = 0\n"
SWIFT_PAD = "        _ = 0\n"
ZIG_PAD = "    _ = 0;\n"
C_PAD = "\t(void)0;\n"
TS_PAD = "    void 0;\n"


def vague_pairs(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [
        (entry.line, entry.message.split("'")[1])
        for entry in found
        if (entry.rule, entry.category) == ("LLM-03", "vague-name")
    ]


def line_of(source: str, marker: str) -> int:
    """One-based line of the single line that contains `marker`."""
    hits = [number for number, text in enumerate(source.splitlines(), 1) if marker in text]
    assert len(hits) == 1, hits
    return hits[0]


# ---------------------------------------------------------------- Go: qualified type, byte slice
GO_HEADER = 'package serve\n\nimport "net/http"\n\n'
GO_HANDLER = (
    'package serve\n\nimport "net/http"\n\n'
    "func Serve(handler http.Handler) error {\n" + GO_PAD * 16 + "\treturn nil\n}\n"
)
GO_COPY = "func Copy(data []byte) error {\n" + GO_PAD * 16 + "\treturn nil\n}\n"
GO_LOAD = "func Load(data Config) error {\n" + GO_PAD * 16 + "\treturn nil\n}\n"


def go_fn(signature: str, first_line: str) -> str:
    """A Go function whose binding is on its first body line, then 16 filler lines."""
    return signature + " {\n" + first_line + GO_PAD * 16 + "\treturn nil\n}\n"


GO_BUILD = go_fn(
    "func Build(fn func()) error", "\thandler := http.HandlerFunc(fn)\n\t_ = handler\n"
)
GO_CHAIN = go_fn(
    "func Chain(protection *Protection) error",
    "\thandler := protection.Handler(nil)\n\t_ = handler\n",
)
GO_NEW = go_fn("func Run(t *testing.T) error", "\thandler := newTestHandler(t)\n\t_ = handler\n")
GO_STAGE = go_fn("func Stage(n int) error", "\tdata := make([]byte, n)\n\t_ = data\n")
GO_COMPUTE = go_fn("func Compute(f *File) error", "\tresult := f.Compute()\n\t_ = result\n")
GO_SOURCE = GO_HANDLER + "\n" + GO_COPY + "\n" + GO_LOAD


class GoRoleExemptionTests(unittest.TestCase):
    def test_qualified_type_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(GO_HANDLER, "serve.go"), [])

    def test_byte_slice_data_param_is_exempt(self) -> None:
        self.assertEqual(vague_pairs("package serve\n\n" + GO_COPY, "copy.go"), [])

    def test_constructor_and_callee_naming_the_noun_are_exempt(self) -> None:
        # `http.HandlerFunc(...)`, a method `protection.Handler(...)`, `newTestHandler(t)`, `make([]byte, n)`
        source = GO_HEADER + GO_BUILD + "\n" + GO_CHAIN + "\n" + GO_NEW + "\n" + GO_STAGE
        self.assertEqual(vague_pairs(source, "serve.go"), [])

    def test_config_typed_data_param_is_still_flagged(self) -> None:
        self.assertEqual(
            vague_pairs(GO_SOURCE, "serve.go"),
            [(line_of(GO_SOURCE, "func Load("), "data")],
        )

    def test_callee_naming_another_noun_is_still_flagged(self) -> None:
        # `f.Compute()` names no vague noun, so the receiver's method call stays flagged
        source = GO_HEADER + GO_COMPUTE
        self.assertEqual(
            vague_pairs(source, "compute.go"),
            [(line_of(source, "result := f.Compute()"), "result")],
        )


# ---------------------------------------------------------------- Swift: type, constructor, closures
def swift_func(signature: str, first_line: str = "") -> str:
    """A method whose binding (if any) is on its first body line, then 16 filler lines."""
    return f"    {signature} {{\n" + first_line + SWIFT_PAD * 16 + "        return true\n    }\n"


SWIFT_VALIDATE = swift_func("func validate(info: DropInfo) -> Bool")
SWIFT_BUILD = swift_func("func build() -> Bool", "        let info = DropInfo()\n")
SWIFT_LOAD = swift_func("func load(data: Config) -> Bool")
SWIFT_RUN = swift_func("func run() -> Bool", "        let result = compute()\n")
SWIFT_SOURCE = "class Dropper {\n" + SWIFT_VALIDATE + SWIFT_BUILD + SWIFT_LOAD + SWIFT_RUN + "}\n"
SWIFT_SHOW = (
    "    func show(items: [Item]) -> Bool {\n"
    "        ForEach(items) { item in\n" + SWIFT_PAD * 16 + "        }\n"
    "        return true\n    }\n"
)
SWIFT_WAIT = (
    "    func wait() async -> Bool {\n"
    "        let value = await withCheckedContinuation { result in\n"
    + SWIFT_PAD * 16
    + "        }\n"
    + "        return value\n    }\n"
)
SWIFT_PERFORM = (
    "    func perform(items: [Item]) -> Bool {\n"
    "        pump(items) { result in\n" + SWIFT_PAD * 16 + "        }\n"
    "        return true\n    }\n"
)


class SwiftRoleExemptionTests(unittest.TestCase):
    def test_declared_type_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(
            vague_pairs("class Dropper {\n" + SWIFT_VALIDATE + "}\n", "Dropper.swift"), []
        )

    def test_constructed_type_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(
            vague_pairs("class Dropper {\n" + SWIFT_BUILD + "}\n", "Dropper.swift"), []
        )

    def test_foreach_element_and_continuation_closure_params_are_exempt(self) -> None:
        source = "class Viewer {\n" + SWIFT_SHOW + SWIFT_WAIT + "}\n"
        self.assertEqual(vague_pairs(source, "Viewer.swift"), [])

    def test_other_type_plain_call_and_other_closure_still_flagged(self) -> None:
        self.assertEqual(
            vague_pairs(SWIFT_SOURCE, "Dropper.swift"),
            [
                (line_of(SWIFT_SOURCE, "func load("), "data"),
                (line_of(SWIFT_SOURCE, "let result = compute()"), "result"),
            ],
        )

    def test_closure_passed_to_a_plain_function_is_still_flagged(self) -> None:
        source = "class Viewer {\n" + SWIFT_PERFORM + "}\n"
        self.assertEqual(
            vague_pairs(source, "Viewer.swift"),
            [(line_of(source, "pump(items) { result in"), "result")],
        )


# ---------------------------------------------------------------- Zig: type word, byte array, reflection
def zig_fn(signature: str, body: str) -> str:
    return signature + " {\n" + body + ZIG_PAD * 16 + "}\n"


ZIG_HEADER = 'const std = @import("std");\n\n'
ZIG_PLACE = zig_fn(
    "fn place(data: PlacementData, cursor: *Cursor) void",
    "    const item = cursor.item();\n    _ = data;\n    _ = item;\n",
)
ZIG_COPY = zig_fn("fn copy(data: []const u8) void", "    _ = data;\n")
ZIG_LOAD = zig_fn("fn load(data: Config) void", "    _ = data;\n")
ZIG_WALK = zig_fn(
    "fn walk(cursor: *Cursor) void", "    const item = makeItem(cursor);\n    _ = item;\n"
)
ZIG_SOURCE = ZIG_HEADER + ZIG_PLACE + "\n" + ZIG_COPY + "\n" + ZIG_LOAD + "\n" + ZIG_WALK
ZIG_REFLECT = zig_fn(
    "fn reflect(comptime T: type) void",
    '    const info = @typeInfo(T).@"enum";\n    _ = info;\n',
)
ZIG_STAGE = zig_fn(
    "fn stage(n: usize) void", "    var data: [32]u8 = undefined;\n    _ = data;\n    _ = n;\n"
)
ZIG_PROBE = zig_fn(
    "fn probe(path: []const u8) void", "    const info = load(path);\n    _ = info;\n"
)
ZIG_WIDE = zig_fn(
    "fn widen(n: usize) void", "    var data: [32]u32 = undefined;\n    _ = data;\n    _ = n;\n"
)


class ZigRoleExemptionTests(unittest.TestCase):
    def test_placement_data_type_and_byte_slice_are_exempt(self) -> None:
        self.assertEqual(vague_pairs(ZIG_HEADER + ZIG_PLACE + "\n" + ZIG_COPY, "place.zig"), [])

    def test_item_from_accessor_call_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(ZIG_HEADER + ZIG_PLACE, "place.zig"), [])

    def test_reflected_info_and_fixed_byte_array_are_exempt(self) -> None:
        source = ZIG_HEADER + ZIG_REFLECT + "\n" + ZIG_STAGE
        self.assertEqual(vague_pairs(source, "reflect.zig"), [])

    def test_config_data_non_accessor_item_and_wide_array_still_flagged(self) -> None:
        self.assertEqual(
            vague_pairs(ZIG_SOURCE, "place.zig"),
            [
                (line_of(ZIG_SOURCE, "fn load("), "data"),
                (line_of(ZIG_SOURCE, "const item = makeItem"), "item"),
            ],
        )

    def test_call_result_named_info_and_wide_array_still_flagged(self) -> None:
        source = ZIG_HEADER + ZIG_PROBE + "\n" + ZIG_WIDE
        self.assertEqual(
            vague_pairs(source, "probe.zig"),
            [
                (line_of(source, "const info = load(path)"), "info"),
                (line_of(source, "var data: [32]u32"), "data"),
            ],
        )


# ---------------------------------------------------------------- C: type word, byte buffer, callback
def c_fn(signature: str, first_line: str = "") -> str:
    """A C function whose binding (if any) is on its first body line, then 16 filler lines."""
    return signature + " {\n" + first_line + C_PAD * 16 + "\treturn 0;\n}\n"


C_HEADER = "#include <stdint.h>\n\n"
C_WALK = c_fn(
    "static int walk(const struct assoc_array *array)",
    "\tstruct assoc_array_walk_result result;\n\t(void)result;\n",
)
C_HANDLE = c_fn("static void handle(struct implicit_conversion_data *data)", "\t(void)data;\n")
C_COPY = c_fn("static void copy(const uint8_t *data, unsigned int size)")
C_FLAT = c_fn("static void flat(const unsigned char *data)")
C_FILL = c_fn("static void fill(void)", "\tu8 data[16];\n\t(void)data;\n")
C_SCALAR = c_fn("static void scalar(void)", "\tu8 data;\n\t(void)data;\n")
C_TALLY = c_fn("static int tally(void)", "\tint result = 0;\n\t(void)result;\n")
C_LOAD = c_fn("static void load(struct config *data)")
C_CALLBACK = (
    "static int run_cb(void *data, unsigned int flags)\n{\n"
    + C_PAD * 16
    + "\treturn helper(data, flags);\n}\n\n"
    + "static int helper(void *data, unsigned int flags)\n{\n"
    + C_PAD * 16
    + "\treturn (int)flags;\n}\n\n"
    + "static int plain(void *data)\n{\n"
    + C_PAD * 16
    + "\treturn 0;\n}\n\n"
    + "static void install(void)\n{\n\tregister_cb(run_cb, 0);\n}\n"
)


class CRoleExemptionTests(unittest.TestCase):
    def test_struct_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(C_HEADER + C_WALK, "walk.c"), [])
        self.assertEqual(vague_pairs(C_HEADER + C_HANDLE, "handle.c"), [])

    def test_byte_pointer_and_array_are_exempt(self) -> None:
        self.assertEqual(vague_pairs(C_HEADER + C_COPY + C_FLAT + C_FILL, "copy.c"), [])

    def test_void_context_of_address_taken_callback_and_its_helper_are_exempt(self) -> None:
        source = C_HEADER + C_CALLBACK
        self.assertEqual(
            vague_pairs(source, "cb.c"),
            [(line_of(source, "static int plain("), "data")],
        )

    def test_scalar_byte_plain_result_and_other_struct_still_flagged(self) -> None:
        source = C_HEADER + C_SCALAR + C_TALLY + C_LOAD
        self.assertEqual(
            vague_pairs(source, "flagged.c"),
            [
                (line_of(source, "u8 data;"), "data"),
                (line_of(source, "int result = 0;"), "result"),
                (line_of(source, "static void load("), "data"),
            ],
        )


# ---------------------------------------------------------------- TypeScript: interface, loop element
def ts_fn(signature: str, first_line: str = "") -> str:
    return signature + " {\n" + first_line + TS_PAD * 16 + "  draw(0);\n}\n"


TS_FIRE = ts_fn("export function fire(data: IWaitUntilData<T>): void")
TS_RENDER = (
    "export class Strip {\n"
    "  render(start: number): void {\n"
    "    for (let index = start; index < this._items.length; index++) {\n"
    "      const item = this._items[index];\n" + TS_PAD * 16 + "      draw(item);\n"
    "    }\n"
    "  }\n"
    "}\n"
)
TS_EACH = (
    "export class Strip {\n"
    "  each(items: number[]): void {\n"
    "    for (const entry of items) {\n"
    "      const item = items[0];\n" + TS_PAD * 16 + "      draw(entry, item);\n"
    "    }\n"
    "  }\n"
    "}\n"
)
TS_LOAD = ts_fn("export function load(data: Config): void", "  draw(data);\n")
TS_TALLY = ts_fn(
    "export function tally(): number", "  const result = compute();\n  draw(result);\n"
)


class TypeScriptRoleExemptionTests(unittest.TestCase):
    def test_interface_with_generic_arguments_names_its_data_param(self) -> None:
        self.assertEqual(vague_pairs(TS_FIRE, "fire.ts"), [])

    def test_element_of_indexed_c_style_loop_body_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(TS_RENDER, "strip.ts"), [])

    def test_element_of_for_of_body_config_param_and_plain_call_still_flagged(self) -> None:
        source = TS_LOAD + TS_TALLY + TS_EACH
        self.assertEqual(
            vague_pairs(source, "strip.ts"),
            [
                (line_of(source, "export function load("), "data"),
                (line_of(source, "const result = compute()"), "result"),
                (line_of(source, "const item = items[0]"), "item"),
            ],
        )


# ---------------------------------------------------------------- byte-buffer type spellings
class ByteBufferTypeTests(unittest.TestCase):
    def test_byte_buffer_spellings_are_recognised(self) -> None:
        spellings = (
            "[]const u8", "[]u8", "[]byte", "&[u8]", "&mut [u8]", "Vec<u8>", "Buffer",
            "Uint8Array", ": Uint8Array", "bytes", "[UInt8]?", "Data", "[16]u8",
        )  # fmt: skip
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                self.assertTrue(is_byte_buffer_type(spelling))

    def test_c_byte_element_is_a_buffer_only_behind_a_pointer_or_array(self) -> None:
        for spelling in ("u8", "uint8_t", "unsigned char", "const char"):
            with self.subTest(spelling=spelling):
                self.assertTrue(is_byte_buffer_type(spelling, indirect=True))
                self.assertFalse(is_byte_buffer_type(spelling))

    def test_other_types_are_not_byte_buffers(self) -> None:
        spellings = (
            "Config", "PlacementData", "[]Config", "Vec<Config>", "Option<Vec<u8>>", "[16]u32",
            None,
        )  # fmt: skip
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                self.assertFalse(is_byte_buffer_type(spelling))


class TypeWordTests(unittest.TestCase):
    def test_last_word_of_qualified_tagged_and_generic_types(self) -> None:
        cases = {
            "http.Handler": "handler",
            ": IWaitUntilData<T>": "data",
            "struct assoc_array_walk_result": "result",
            "Config": "config",
        }
        for text, word in cases.items():
            with self.subTest(text=text):
                self.assertEqual(type_word(text), word)

    def test_constructed_type_must_be_capitalised(self) -> None:
        self.assertEqual(type_word("DropInfo", constructed=True), "info")
        self.assertIsNone(type_word("compute", constructed=True))
        self.assertIsNone(type_word(None))


if __name__ == "__main__":
    unittest.main()
