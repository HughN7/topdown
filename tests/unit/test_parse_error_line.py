"""Syntax-error lines name the first ERROR or MISSING node, not the root."""

from __future__ import annotations

import unittest

from ._oracle import parse


def _reported_line(source: str, path: str) -> int:
    """The N in the single `path:N:` syntax-error diagnostic the parse reports."""
    parsed = parse(source, path)
    (message,) = parsed.parse_errors
    prefix = f"{path}:"
    assert message.startswith(prefix), message
    return int(message[len(prefix) :].split(":", 1)[0])


class FirstErrorLineTests(unittest.TestCase):
    def test_unclosed_function_in_a_whole_file_error_reports_its_start(self) -> None:
        unclosed = (
            "func a() -> Int {\n    return 1\n}\n\nfunc b() -> Int {\n    let x = 2\n"
            "    return x\n\nfunc c() -> Int {\n    return 3\n}\nfunc d() {}\nlet z = 1\n"
        )
        self.assertEqual(_reported_line(unclosed, "mod.swift"), 5)

    def test_missing_brace_at_end_of_file_reports_the_unclosed_block(self) -> None:
        missing_brace = (
            "import Foundation\n\nstruct Counter {\n    var count = 0\n\n"
            "    mutating func increment() {\n        if count > 10 {\n"
            "            count = 0\n\n        count += 1\n    }\n\n"
            '    func describe() -> String { "\\(count)" }\n}\n'
        )
        self.assertEqual(_reported_line(missing_brace, "mod.swift"), 3)

    def test_one_line_errors_stay_on_line_one(self) -> None:
        cases = (
            ("mod.swift", "func f( {\n"),
            ("mod.rs", "fn f( {\n"),
            ("mod.py", "def f(:\n"),
        )
        for path, source in cases:
            with self.subTest(path=path):
                self.assertEqual(_reported_line(source, path), 1)

    def test_inner_error_keeps_its_own_line(self) -> None:
        inner = (
            "import CoreGraphics\n\n"
            '@_silgen_name("CGSMainConnectionID")\n'
            "func mainConnectionID() -> Int32\n\n"
            "func connection() -> Int32 {\n"
            "    return mainConnectionID()\n"
            "}\n"
        )
        self.assertEqual(_reported_line(inner, "mod.swift"), 4)


if __name__ == "__main__":
    unittest.main()
