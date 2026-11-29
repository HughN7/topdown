"""LLM-03 vague-name exemptions by role (S9): type word, byte buffer, `.item()` accessor, constructor.

Each fixture function holds more than 15 code lines, so the scope gate cannot exempt it: a case
is exempt only because of the role under test. The still-flagged twin of every case sits in the
same source, so a passing exemption cannot come from a detector that flags nothing.
"""

# ruff: noqa: E501
from __future__ import annotations

import unittest

from topdown.core.roles.byte_buffers import is_byte_buffer_type

from ._oracle import NO_TIER_TAGS_TOML, check_source

GO_PAD = "\t_ = 0\n"
SWIFT_PAD = "        _ = 0\n"
ZIG_PAD = "    _ = 0;\n"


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
GO_HANDLER = (
    'package serve\n\nimport "net/http"\n\n'
    "func Serve(handler http.Handler) error {\n" + GO_PAD * 16 + "\treturn nil\n}\n"
)
GO_COPY = "func Copy(data []byte) error {\n" + GO_PAD * 16 + "\treturn nil\n}\n"
GO_LOAD = "func Load(data Config) error {\n" + GO_PAD * 16 + "\treturn nil\n}\n"
GO_METHOD = (
    "func Read(f *File) error {\n\tdata := f.Data()\n\t_ = data\n"
    + GO_PAD * 16
    + "\treturn nil\n}\n"
)
GO_SOURCE = GO_HANDLER + "\n" + GO_COPY + "\n" + GO_LOAD


class GoRoleExemptionTests(unittest.TestCase):
    def test_qualified_type_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(GO_HANDLER, "serve.go"), [])

    def test_byte_slice_data_param_is_exempt(self) -> None:
        self.assertEqual(vague_pairs("package serve\n\n" + GO_COPY, "copy.go"), [])

    def test_config_typed_data_param_is_still_flagged(self) -> None:
        self.assertEqual(
            vague_pairs(GO_SOURCE, "serve.go"),
            [(line_of(GO_SOURCE, "func Load("), "data")],
        )

    def test_method_result_named_after_its_name_is_still_flagged(self) -> None:
        # `f.Data()` is a method call, not a constructor: its receiver makes it no type name
        source = "package serve\n\n" + GO_METHOD
        self.assertEqual(
            vague_pairs(source, "read.go"), [(line_of(source, "data := f.Data()"), "data")]
        )


# ---------------------------------------------------------------- Swift: declared type, constructor
def swift_func(signature: str, first_line: str = "") -> str:
    """A method whose binding (if any) is on its first body line, then 16 filler lines."""
    return f"    {signature} {{\n" + first_line + SWIFT_PAD * 16 + "        return true\n    }\n"


SWIFT_VALIDATE = swift_func("func validate(info: DropInfo) -> Bool")
SWIFT_BUILD = swift_func("func build() -> Bool", "        let info = DropInfo()\n")
SWIFT_LOAD = swift_func("func load(data: Config) -> Bool")
SWIFT_RUN = swift_func("func run() -> Bool", "        let result = compute()\n")
SWIFT_SOURCE = "class Dropper {\n" + SWIFT_VALIDATE + SWIFT_BUILD + SWIFT_LOAD + SWIFT_RUN + "}\n"


class SwiftRoleExemptionTests(unittest.TestCase):
    def test_declared_type_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(
            vague_pairs("class Dropper {\n" + SWIFT_VALIDATE + "}\n", "Dropper.swift"), []
        )

    def test_constructed_type_named_after_its_last_word_is_exempt(self) -> None:
        self.assertEqual(
            vague_pairs("class Dropper {\n" + SWIFT_BUILD + "}\n", "Dropper.swift"), []
        )

    def test_other_type_and_plain_call_still_flagged(self) -> None:
        self.assertEqual(
            vague_pairs(SWIFT_SOURCE, "Dropper.swift"),
            [
                (line_of(SWIFT_SOURCE, "func load("), "data"),
                (line_of(SWIFT_SOURCE, "let result = compute()"), "result"),
            ],
        )


# ---------------------------------------------------------------- Zig: type word, byte slice, .item()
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


class ZigRoleExemptionTests(unittest.TestCase):
    def test_placement_data_type_and_byte_slice_are_exempt(self) -> None:
        self.assertEqual(vague_pairs(ZIG_HEADER + ZIG_PLACE + "\n" + ZIG_COPY, "place.zig"), [])

    def test_item_from_accessor_call_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(ZIG_HEADER + ZIG_PLACE, "place.zig"), [])

    def test_config_data_and_non_accessor_item_still_flagged(self) -> None:
        self.assertEqual(
            vague_pairs(ZIG_SOURCE, "place.zig"),
            [
                (line_of(ZIG_SOURCE, "fn load("), "data"),
                (line_of(ZIG_SOURCE, "const item = makeItem"), "item"),
            ],
        )


# ---------------------------------------------------------------- byte-buffer type spellings
class ByteBufferTypeTests(unittest.TestCase):
    def test_byte_buffer_spellings_are_recognised(self) -> None:
        spellings = (
            "[]const u8", "[]u8", "[]byte", "&[u8]", "&mut [u8]", "Vec<u8>", "Buffer",
            "Uint8Array", ": Uint8Array", "bytes", "[UInt8]?", "Data",
        )  # fmt: skip
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                self.assertTrue(is_byte_buffer_type(spelling))

    def test_other_types_are_not_byte_buffers(self) -> None:
        spellings = ("Config", "PlacementData", "[]Config", "Vec<Config>", "Option<Vec<u8>>", None)
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                self.assertFalse(is_byte_buffer_type(spelling))


if __name__ == "__main__":
    unittest.main()
