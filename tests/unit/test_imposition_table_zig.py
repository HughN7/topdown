"""Imposition table, Zig: what a snippet imposes (exempt) or flags, one row per case.

Each row is (case, path, source, probe, expected). Probes are listed in _imposition_rows.py.
Positive twins sit next to the negative rows they were written against.
"""

from __future__ import annotations

import unittest

from ._imposition_rows import Row, check_rows, finding_rows

ZIG_EXPORT_FN = (
    "export fn handle(first: u8, second: u8, third: u8, fourth: u8, fifth: u8) void {}\n"
)
ZIG_CALLCONV_FN = (
    "pub fn handle(first: u8, second: u8, third: u8, fourth: u8, fifth: u8) "
    "callconv(lib.calling_conv) void {}\n"
)
ZIG_PLAIN_FN = "pub fn handle(first: u8, second: u8, third: u8, fourth: u8, fifth: u8) void {}\n"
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

ROWS: tuple[Row, ...] = (
    # Role IMPOSED_SIGNATURE: export and an explicit callconv clause are the C ABI.
    Row("export-fn-exempt", "handle.zig", ZIG_EXPORT_FN, "arity", []),
    Row("plain-fn-still-counts", "handle.zig", ZIG_PLAIN_FN, "arity", [1]),
    # Ghostty spells its C ABI as callconv(lib.calling_conv); any explicit clause is the ABI.
    Row("explicit-callconv-clause-exempt", "handle.zig", ZIG_CALLCONV_FN, "arity", []),
    # Signature families: three functions with one list are a table only with table evidence.
    Row(
        "family-of-three-with-table-warns",
        "draw.zig",
        ZIG_FAMILY_OF_THREE + ZIG_TABLE,
        "arity/warn",
        [1, 2, 3],
    ),
    Row(
        "family-of-three-with-table-does-not-block",
        "draw.zig",
        ZIG_FAMILY_OF_THREE + ZIG_TABLE,
        "arity/block",
        [],
    ),
    Row(
        "family-of-three-without-table-flagged", "draw.zig", ZIG_FAMILY_OF_THREE, "arity", [1, 2, 3]
    ),
    Row("family-of-two-still-counts", "draw.zig", "".join(ZIG_FAMILY_OF_TWO), "arity", [1, 2]),
    Row(
        "renamed-parameter-is-not-a-family",
        "draw.zig",
        ZIG_FAMILY_RENAMED_PARAM,
        "arity",
        [1, 2, 3],
    ),
)


class ZigImpositionTableTests(unittest.TestCase):
    def test_finding_rows(self) -> None:
        check_rows(self, finding_rows(ROWS))


if __name__ == "__main__":
    unittest.main()
