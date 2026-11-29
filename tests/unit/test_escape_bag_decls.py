"""CANON-03/escape-bag sees through a same-file type alias (Swift typealias, Rust type)."""

from __future__ import annotations

import unittest

from ._oracle import check_source


# [L0] (Line, Level, Message) Of escape-bag
def bags(source: str, path: str) -> list[tuple[int, str, str]]:
    return [
        (v.line, v.level, v.message)
        for v in check_source(source, path)
        if v.rule == "CANON-03" and v.category == "escape-bag"
    ]


class AliasEscapeTests(unittest.TestCase):
    # [L0] Swift alias in parameter and return
    def test_swift_alias_in_signature(self) -> None:
        source = (
            "typealias Bag = [String: Any]\nfunc decode(bag: Bag) -> Bag {\n    return bag\n}\n"
        )
        found = bags(source, "Sources/App/Bag.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "block"), (2, "block")])
        self.assertIn("Bag (= [String: Any])", found[0][2])

    # [L0] Rust alias in parameter
    def test_rust_alias_in_parameter(self) -> None:
        source = (
            "use std::any::Any;\ntype Bag = Box<dyn Any>;\n"
            "pub fn decode(bag: Bag) -> usize {\n    let _ = bag;\n    0\n}\n"
        )
        found = bags(source, "src/bag.rs")
        self.assertEqual([(line, level) for line, level, _ in found], [(3, "block")])

    # [L0] A typed alias is clean
    def test_typed_alias_is_clean(self) -> None:
        source = (
            "typealias Row = [String: Int]\nfunc decode(row: Row) -> Row {\n    return row\n}\n"
        )
        self.assertEqual(bags(source, "Sources/App/Bag.swift"), [])

    # [L0] The declaration alone is not a finding
    def test_alias_declaration_alone_is_not_a_finding(self) -> None:
        self.assertEqual(bags("typealias Bag = [String: Any]\n", "Sources/App/Bag.swift"), [])


if __name__ == "__main__":
    unittest.main()
