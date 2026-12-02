"""LLM-02/panic-unwrap: a subscript with a literal key is a runtime lookup, not a static invariant.

A literal-argument call (`URL(string: "https://...")!`) is exempt because its literal makes the
result a fixed value. A subscript (`dict["k"]!`) parses as a call too, but its key is looked up
in data that can lack it, so the literal does not prove the force-unwrap safe.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.support.twins import assert_exempt, rule_findings
from tests.unit._oracle import check_source

ROOT_DIR = Path(__file__).resolve().parents[2]
SOURCE_PATH = "Sources/App/F.swift"


# [L0] The LLM-02 Rows Of A Pack's Text
def llm02_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("| `LLM-02` |")]


# [L0] (Line, Level) Of Each panic-unwrap Finding In A Source
def found(source: str, path: str) -> list[tuple[int, str]]:
    return [(v.line, v.level) for v in check_source(source, path) if v.category == "panic-unwrap"]


class LiteralSubscriptForceTests(unittest.TestCase):
    # [L0] A string-literal dictionary key may be missing at runtime, so `!` on it is reported
    def test_string_key_subscript_force_unwrap_reported(self) -> None:
        source = 'func run(dict: [String: Int]) -> Int {\n    return dict["k"]!\n}\n'
        self.assertEqual(found(source, SOURCE_PATH), [(2, "warn")])

    # [L0] An integer-literal key into an optional-returning subscript is reported too
    def test_integer_key_subscript_force_unwrap_reported(self) -> None:
        source = "func run(map: [Int: Int]) -> Int {\n    return map[0]!\n}\n"
        self.assertEqual(found(source, SOURCE_PATH), [(2, "warn")])

    # [L0] A forced cast of a literal-key subscript is reported
    def test_string_key_subscript_forced_cast_reported(self) -> None:
        source = 'func run(dict: [String: Any]) -> Int {\n    return dict["k"] as! Int\n}\n'
        self.assertEqual(found(source, SOURCE_PATH), [(2, "warn")])

    # [L0] A variable-key subscript is reported (twin: the literal key is the only difference)
    def test_variable_key_subscript_still_reported(self) -> None:
        source = "func run(dict: [String: Int], key: String) -> Int {\n    return dict[key]!\n}\n"
        self.assertEqual(found(source, SOURCE_PATH), [(2, "warn")])


class LiteralCallStillExemptTests(unittest.TestCase):
    # [L0] A real call whose arguments are all literals is still an exempt static invariant
    def test_literal_call_force_unwrap_still_exempt(self) -> None:
        source = 'import Foundation\nlet home = URL(string: "https://example.com")!\n'
        self.assertEqual(found(source, SOURCE_PATH), [])

    # [L0] A forced cast of a real literal-argument call is still exempt
    def test_literal_call_forced_cast_still_exempt(self) -> None:
        source = (
            "import Foundation\n"
            'let kind = NSClassFromString("CAEmitterBehavior") as! NSObject.Type\n'
        )
        self.assertEqual(found(source, SOURCE_PATH), [])

    # [L0] One change (the literal argument becomes a variable) makes the same force-unwrap fire
    def test_force_unwrap_of_a_variable_argument_fires(self) -> None:
        assert_exempt(
            self,
            lambda text: rule_findings(text, SOURCE_PATH, "LLM-02"),
            "import Foundation\nlet home = URL(string: link)!\n",
            'import Foundation\nlet home = URL(string: "https://example.com")!\n',
            expected=(2, "LLM-02/panic-unwrap"),
        )

    # [L0] One change (the literal argument becomes a variable) makes the same forced cast fire
    def test_forced_cast_of_a_variable_argument_fires(self) -> None:
        exempt = (
            "import Foundation\n"
            'let kind = NSClassFromString("CAEmitterBehavior") as! NSObject.Type\n'
        )
        assert_exempt(
            self,
            lambda text: rule_findings(text, SOURCE_PATH, "LLM-02"),
            "import Foundation\nlet kind = NSClassFromString(name) as! NSObject.Type\n",
            exempt,
            expected=(2, "LLM-02/panic-unwrap"),
        )


class SwiftPackRowTests(unittest.TestCase):
    # [L0] The Swift pack's LLM-02 row names the forced cast `as!`, which the rule reports
    def test_swift_llm02_row_names_forced_cast(self) -> None:
        text = (ROOT_DIR / "languages" / "swift.md").read_text(encoding="utf-8")
        rows = llm02_rows(text)
        self.assertEqual(len(rows), 1)
        self.assertIn("`as!`", rows[0])


class SubscriptTestScopeTests(unittest.TestCase):
    # [L0] A literal-key subscript in a test path is skipped
    def test_test_path_subscript_skipped(self) -> None:
        source = 'func run(dict: [String: Int]) -> Int {\n    return dict["k"]!\n}\n'
        self.assertEqual(found(source, "Tests/AppTests/FTests.swift"), [])

    # [L0] A literal-key subscript inside an XCTest method of a source file is skipped
    def test_xctest_method_subscript_skipped(self) -> None:
        source = (
            "import XCTest\nfinal class FTests: XCTestCase {\n    func testLookup() {\n"
            '        let value = dictionary["k"]!\n        XCTAssertNotNil(value)\n    }\n}\n'
        )
        self.assertEqual(found(source, SOURCE_PATH), [])

    # [L0] One change (the file moves out of a Tests folder) makes the same subscript fire
    def test_same_subscript_outside_a_test_path_fires(self) -> None:
        source = 'func run(dict: [String: Int]) -> Int {\n    return dict["k"]!\n}\n'
        twin = rule_findings(source, "Sources/App/Lookup.swift", "LLM-02")
        self.assertIn((2, "LLM-02/panic-unwrap"), twin)

    # [L0] One change (the class stops being an XCTestCase) makes the same subscript fire
    def test_same_subscript_in_a_non_xctest_method_fires(self) -> None:
        body = (
            "import XCTest\nfinal class FTests: {base} {{\n    func testLookup() {{\n"
            '        let value = dictionary["k"]!\n        XCTAssertNotNil(value)\n    }}\n}}\n'
        )
        assert_exempt(
            self,
            lambda text: rule_findings(text, SOURCE_PATH, "LLM-02"),
            body.format(base="NSObject"),
            body.format(base="XCTestCase"),
            expected=(4, "LLM-02/panic-unwrap"),
        )


if __name__ == "__main__":
    unittest.main()
