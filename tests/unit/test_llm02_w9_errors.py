"""LLM-02 wave 9: Swift forced casts, Task-dropped `try?`, and Option-typed `Err(_) => None`."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source

SWIFT_PATH = "Sources/App/Cast.swift"
RUST_PATH = "src/opt.rs"


# [L0] Line Numbers Of One LLM-02 Category In One Source
def _lines(source: str, path: str, category: str) -> list[int]:
    return [
        v.line for v in check_source(source, path) if v.rule == "LLM-02" and v.category == category
    ]


class SwiftForcedCastTests(unittest.TestCase):
    # [L0] A forced cast traps at runtime just like a force-unwrap, so it is reported the same way
    def test_as_bang_is_panic_unwrap(self) -> None:
        source = "func unwrap(value: Any) -> Int {\n    return value as! Int\n}\n"
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [2])

    # [L0] A forced cast to an optional with a nil-coalescing default still traps on a wrong type
    def test_as_bang_optional_target_with_default_is_flagged(self) -> None:
        source = (
            "func options(store: Store) -> [String: Any] {\n"
            "    let raw = store.options as! [String: Any]? ?? [:]\n"
            "    return raw\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [2])

    # [L0] Conditional casts (`as?`) and plain casts (`as`) never trap, so they are not reported
    def test_as_question_and_plain_as_are_not_forced(self) -> None:
        source = (
            "func kinds(x: Any, s: String) -> Int? {\n"
            "    let a = x as? Int\n"
            "    let b = s as String\n"
            "    return a\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [])

    # [L0] Test paths are skipped for a forced cast, as they are for `!`
    def test_as_bang_in_test_path_skipped(self) -> None:
        source = "func unwrap(value: Any) -> Int {\n    return value as! Int\n}\n"
        self.assertEqual(_lines(source, "Tests/AppTests/CastTests.swift", "panic-unwrap"), [])

    # [L0] A cast of an all-literal call is exempt, the same static-invariant rule `!` has
    def test_as_bang_on_literal_call_is_a_static_invariant(self) -> None:
        source = (
            "import Foundation\n"
            'let kind = NSClassFromString("CAEmitterBehavior") as! NSObject.Type\n'
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [])


if __name__ == "__main__":
    unittest.main()
