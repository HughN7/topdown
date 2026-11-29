"""LLM-02 Swift/Rust parity gaps (audit I9): Swift `try!` and force-unwrap as panic-unwrap."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_table import ROWS_BY_KEY

AUDIT_REPRO = (
    "import Foundation\nfunc work() throws {}\nfunc run(text: String) -> String {\n"
    "    try! work()\n    let url = URL(string: text)!\n    return url.host!\n}\n"
)


# [L0] (Line, Level) Of One Category
def found(source: str, path: str, category: str) -> list[tuple[int, str]]:
    return [(v.line, v.level) for v in check_source(source, path) if v.category == category]


class SwiftForceUnwrapTests(unittest.TestCase):
    # [L0] The audit repro reports all three sites
    def test_audit_repro(self) -> None:
        got = found(AUDIT_REPRO, "Sources/App/F.swift", "panic-unwrap")
        self.assertEqual(got, [(4, "warn"), (5, "warn"), (6, "warn")])

    # [L0] An all-literal call is a static invariant
    def test_literal_url_is_a_static_invariant(self) -> None:
        source = 'import Foundation\nlet home = URL(string: "https://example.com")!\n'
        self.assertEqual(found(source, "Sources/App/F.swift", "panic-unwrap"), [])

    # [L0] Plain try and optional chaining are fine
    def test_plain_try_and_optional_chaining_ok(self) -> None:
        source = (
            "func work() throws -> Int { 1 }\nfunc run(box: Box?) throws -> Int {\n"
            "    let value = try work()\n    return value + (box?.count ?? 0)\n}\n"
        )
        self.assertEqual(found(source, "Sources/App/F.swift", "panic-unwrap"), [])

    # [L0] Prefix negation and != are not force-unwraps
    def test_negation_and_not_equal_are_not_force_unwraps(self) -> None:
        source = "func run(flag: Bool, a: Int, b: Int) -> Bool {\n    return !flag && a != b\n}\n"
        self.assertEqual(found(source, "Sources/App/F.swift", "panic-unwrap"), [])

    # [L0] Test paths are skipped
    def test_test_path_skipped(self) -> None:
        self.assertEqual(found(AUDIT_REPRO, "Tests/AppTests/FTests.swift", "panic-unwrap"), [])

    # [L0] The rule row lists swift
    def test_row_lists_swift(self) -> None:
        self.assertIn("swift", ROWS_BY_KEY["LLM-02/panic-unwrap"].languages)

    # [L0] IUO types and as! casts are out of scope
    def test_iuo_type_and_as_bang_not_reported(self) -> None:
        source = (
            "import UIKit\nfinal class C {\n    @IBOutlet var label: UILabel!\n"
            "    func f(x: Any) -> Int {\n        return x as! Int\n    }\n}\n"
        )
        self.assertEqual(found(source, "Sources/App/C.swift", "panic-unwrap"), [])

    # [L0] #Preview code is not exempt
    def test_preview_force_unwrap_still_reported(self) -> None:
        source = '#Preview {\n    Link("x", destination: URL(string: text)!)\n}\n'
        self.assertEqual(found(source, "Sources/App/P.swift", "panic-unwrap"), [(2, "warn")])

    # [L0] An interpolated string is not a literal for the exemption
    def test_interpolated_string_is_not_a_literal(self) -> None:
        source = 'import Foundation\nlet u = URL(string: "a\\(b)")!\n'
        self.assertEqual(found(source, "Sources/App/F.swift", "panic-unwrap"), [(2, "warn")])


if __name__ == "__main__":
    unittest.main()
