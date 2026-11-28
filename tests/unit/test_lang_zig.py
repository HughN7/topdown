"""Zig adapter: per-container newspaper order, ambient allocators, test blocks (Task 0.23)."""

from __future__ import annotations

import unittest

from topdown.core.ir.parser_loader import get_language_parser
from topdown.core.models import Violation
from topdown.core.rules.canon01_types import collect_type_units

from ._oracle import check_source, parse

CONTAINER_BOTTOM_UP = (
    "const Store = struct {\n"
    "    fn helper() void {}\n"
    "    pub fn run() void {\n        helper();\n    }\n"
    "};\n"
)
CONTAINER_TOP_DOWN = (
    "const Store = struct {\n"
    "    pub fn run() void {\n        helper();\n    }\n"
    "    fn helper() void {}\n"
    "};\n"
)
RECEIVER_CALL = (
    "const Store = struct {\n"
    "    fn helper(self: *Store) void {\n        _ = self;\n    }\n"
    "    pub fn run(self: *Store) void {\n        self.helper();\n    }\n"
    "};\n"
)
FILE_LEVEL_BOTTOM_UP = "fn helper() void {}\npub fn main() void {\n    helper();\n}\n"
TEST_ABOVE_HELPER = 'test "x" {\n    helper();\n}\nfn helper() void {}\n'
TWO_CONTAINERS = (
    "const First = struct {\n    fn helper() void {}\n};\n"
    "const Second = struct {\n    pub fn run() void {\n        helper();\n    }\n};\n"
)
ALLOCATOR_PARAMS = (
    "fn build(allocator: Allocator, one: u8, two: u8, three: u8, four: u8) void {\n"
    "    _ = allocator;\n}\n"
)
FIVE_PLAIN_PARAMS = "fn build(one: u8, two: u8, three: u8, four: u8, five: u8) void {}\n"
SELF_PARAMS = (
    "const Store = struct {\n"
    "    fn build(self: *Store, one: u8, two: u8, three: u8, four: u8) void {\n"
    "        _ = self;\n    }\n};\n"
)
COMPTIME_TYPE = "fn identity(comptime T: type, value: T) T {\n    return value;\n}\n"
SINGLE_LETTER = (
    "fn total(items: []u8, n: u8) u8 {\n"
    "    var acc: u8 = 0;\n"
    "    for (items) |x| {\n        acc += x;\n    }\n"
    "    return acc + n;\n}\n"
)


# [L0] Findings Of One Rule Category For A Zig Source
def findings(source: str, category: str, path: str = "a.zig") -> list[Violation]:
    return [entry for entry in check_source(source, path) if entry.category == category]


class ZigGrammarTests(unittest.TestCase):
    def setUp(self) -> None:
        _, error = get_language_parser("zig")
        if error is not None and "download" in error.lower():
            self.skipTest(error)

    def test_zig_parses(self) -> None:
        parsed = parse("pub fn main() void {}\n", "a.zig")
        self.assertEqual([entry.name for entry in parsed.blocks[0].top_functions], ["main"])

    def test_container_order(self) -> None:
        found = findings(CONTAINER_BOTTOM_UP, "order")
        self.assertEqual(len(found), 1)
        self.assertIn("'run' calls 'helper' defined above it", found[0].message)
        self.assertEqual(findings(CONTAINER_TOP_DOWN, "order"), [])

    def test_receiver_call_is_an_edge(self) -> None:
        self.assertEqual(len(findings(RECEIVER_CALL, "order")), 1)

    def test_file_level_order(self) -> None:
        self.assertEqual(len(findings(FILE_LEVEL_BOTTOM_UP, "order")), 1)

    def test_containers_are_separate_domains(self) -> None:
        self.assertEqual(findings(TWO_CONTAINERS, "order"), [])

    def test_test_block_no_edge_and_exempt(self) -> None:
        self.assertEqual(findings(TEST_ABOVE_HELPER, "order"), [])

    def test_allocator_ambient_free(self) -> None:
        self.assertEqual(findings(ALLOCATOR_PARAMS, "arity"), [])
        self.assertEqual(len(findings(FIVE_PLAIN_PARAMS, "arity")), 1)

    def test_self_receiver_costs_zero(self) -> None:
        self.assertEqual(findings(SELF_PARAMS, "arity"), [])

    def test_single_letter_names_flagged_with_payloads(self) -> None:
        names = sorted(entry.message for entry in findings(SINGLE_LETTER, "single-char"))
        self.assertEqual(len(names), 2)
        self.assertTrue(any("'n'" in text for text in names))
        self.assertTrue(any("'x'" in text for text in names))

    def test_comptime_type_parameter_is_not_a_binding(self) -> None:
        self.assertEqual(findings(COMPTIME_TYPE, "single-char"), [])

    def test_type_band_counts_container_lines(self) -> None:
        parsed = parse(CONTAINER_TOP_DOWN, "a.zig")
        units = collect_type_units(parsed.blocks[0])
        self.assertEqual([(unit.name, unit.has_functions) for unit in units], [("Store", True)])


if __name__ == "__main__":
    unittest.main()
