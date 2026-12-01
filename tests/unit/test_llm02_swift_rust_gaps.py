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

    # [L0] An implicitly unwrapped optional type annotation is a type, not a force-unwrap
    def test_iuo_type_not_reported(self) -> None:
        source = (
            "import UIKit\nfinal class C {\n    @IBOutlet var label: UILabel!\n"
            "    func f(x: Int) -> Int {\n        return x\n    }\n}\n"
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


def _arm(value: str, ret: str = "String", err: str = "Err(_)") -> str:
    return (
        f"fn run(path: &str) -> {ret} {{\n    match std::fs::read_to_string(path) {{\n"
        f"        Ok(text) => text,\n        {err} => {value},\n    }}\n}}\n"
    )


class RustErrArmTests(unittest.TestCase):
    # [L0] The audit repro reports the default arm
    def test_err_arm_default_string(self) -> None:
        got = found(_arm("String::new()"), "src/e.rs", "default-fallback")
        self.assertEqual(got, [(4, "warn")])

    # [L0] A literal and Default::default() are defaults too
    def test_err_arm_literal_and_default_call(self) -> None:
        for source in (_arm("0", "i32"), _arm("Default::default()", "i32", "Err(..)")):
            self.assertEqual(found(source, "src/e.rs", "default-fallback"), [(4, "warn")])

    # [L0] An arm that reads the error is handling it
    def test_err_arm_that_uses_the_error_is_ok(self) -> None:
        source = _arm("{ log(error); String::new() }", err="Err(error)")
        self.assertEqual(found(source, "src/e.rs", "default-fallback"), [])

    # [L0] A None arm is an Option, not a Result
    def test_none_arm_is_option_not_flagged(self) -> None:
        source = (
            "fn run(map: &Map, key: &str) -> String {\n    match map.get(key) {\n"
            "        Some(v) => v.clone(),\n        None => String::new(),\n    }\n}\n"
        )
        self.assertEqual(found(source, "src/e.rs", "default-fallback"), [])

    # [L0] Returning the error is propagation
    def test_err_arm_returning_an_error_is_ok(self) -> None:
        source = _arm("return Err(Missing)")
        self.assertEqual(found(source, "src/e.rs", "default-fallback"), [])

    # [L0] The audit repro for an empty if-let
    def test_if_let_err_empty_is_discarded(self) -> None:
        source = "fn run(path: &str) {\n    if let Err(_) = std::fs::remove_dir(path) {}\n}\n"
        self.assertEqual(found(source, "src/e.rs", "discarded-error"), [(2, "warn")])

    # [L0] Handling the error or an else branch is fine
    def test_if_let_err_with_handling_or_else_ok(self) -> None:
        handled = "fn run(path: &str) {\n    if let Err(e) = remove_dir(path) { log(e); }\n}\n"
        with_else = (
            "fn run(path: &str) {\n    if let Err(_) = remove_dir(path) {} else { done(); }\n}\n"
        )
        for source in (handled, with_else):
            self.assertEqual(found(source, "src/e.rs", "discarded-error"), [])

    # [L0] Test items are skipped
    def test_test_item_skipped(self) -> None:
        source = (
            '#[test]\nfn t() {\n    let _s = match read("p") {\n        Ok(text) => text,\n'
            "        Err(_) => String::new(),\n    };\n}\n"
        )
        self.assertEqual(found(source, "src/e.rs", "default-fallback"), [])


if __name__ == "__main__":
    unittest.main()
