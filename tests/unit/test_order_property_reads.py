"""CANON-01/order: reads of Swift computed properties and tiny accessors create no edge (R4)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import parse
from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.roles.members import COMPUTED_PROPERTY_NODES, PROPERTY_READ_LANGUAGES
from topdown.core.rules import canon01_layout
from topdown.core.rules.canon01_order import member_call_edges, order_domains
from topdown.core.rules.member_exemptions import property_read_keys
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()

# The audit I6 repro: `isEmpty` is line 5, above `checkoutTitle`, which reads it.
PROPS = (
    "import Foundation\n"
    "\n"
    "final class CartModel {\n"
    "    var items: [Int] = []\n"
    "    var isEmpty: Bool { items.isEmpty }\n"
    "\n"
    "    var checkoutTitle: String {\n"
    '        isEmpty ? "Empty" : "Pay"\n'
    "    }\n"
    "}\n"
)
ROW = (
    "struct Row: View {\n"
    "    private var badgeColor: Color {\n"
    "        let base = Color.red\n"
    "        let faded = base.opacity(0.5)\n"
    "        return faded\n"
    "    }\n"
    "\n"
    "    var body: some View {\n"
    '        Text("x").foregroundColor(badgeColor)\n'
    "    }\n"
    "}\n"
)
BAG = (
    "final class Bag {\n"
    "    var items: [Int] = []\n"
    "\n"
    "    func count() -> Int {\n"
    "        items.count\n"
    "    }\n"
    "\n"
    "    func label(_ p: String) -> String {\n"
    "        return p + String(count())\n"
    "    }\n"
    "}\n"
)
LONG_BAG = (
    "final class Bag {\n"
    "    func compute() -> Int {\n"
    "        let a = 1\n"
    "        let b = a + 1\n"
    "        return b\n"
    "    }\n"
    "\n"
    "    func label(_ p: String) -> String {\n"
    "        return p + String(compute())\n"
    "    }\n"
    "}\n"
)
ONE_ARG_BAG = (
    "final class Bag {\n"
    "    func compute(_ x: Int) -> Int {\n"
    "        x\n"
    "    }\n"
    "\n"
    "    func label(_ p: String) -> String {\n"
    "        return p + String(compute(1))\n"
    "    }\n"
    "}\n"
)
RUST_CART = (
    "struct Cart { items: Vec<u32> }\n"
    "\n"
    "impl Cart {\n"
    "    fn is_empty(&self) -> bool {\n"
    "        self.items.is_empty()\n"
    "    }\n"
    "\n"
    "    pub fn title(&self) -> String {\n"
    '        if self.is_empty() { "empty".into() } else { "pay".into() }\n'
    "    }\n"
    "}\n"
)
RUST_AT = (
    "struct Cart { items: Vec<u32> }\n"
    "\n"
    "impl Cart {\n"
    "    fn at(&self, i: usize) -> u32 {\n"
    "        self.items[i]\n"
    "    }\n"
    "\n"
    "    pub fn title(&self) -> String {\n"
    '        if self.at(0) == 1 { "one".into() } else { "many".into() }\n'
    "    }\n"
    "}\n"
)
PYTHON_RUNNER = (
    "class Runner:\n"
    "    def _helper(self):\n"
    "        return 1\n"
    "\n"
    "    def run(self):\n"
    "        return self._helper()\n"
)
SWIFT_THREE = (
    "final class Bag {\n"
    "    func count() -> Int {\n"
    "        let a = 1\n"
    "        return a\n"
    "    }\n"
    "\n"
    "    func label(_ p: String) -> String {\n"
    "        return p + String(count())\n"
    "    }\n"
    "}\n"
)
SWIFT_FOUR = (
    "final class Bag {\n"
    "    func count() -> Int {\n"
    "        let a = 1\n"
    "        let b = a + 1\n"
    "        return b\n"
    "    }\n"
    "\n"
    "    func label(_ p: String) -> String {\n"
    "        return p + String(count())\n"
    "    }\n"
    "}\n"
)
RUST_THREE = (
    "struct Cart { items: Vec<u32> }\n"
    "\n"
    "impl Cart {\n"
    "    fn is_empty(&self) -> bool {\n"
    "        let n = self.items.len();\n"
    "        n == 0\n"
    "    }\n"
    "\n"
    "    pub fn title(&self) -> String {\n"
    '        if self.is_empty() { "empty".into() } else { "pay".into() }\n'
    "    }\n"
    "}\n"
)
RUST_FOUR = (
    "struct Cart { items: Vec<u32> }\n"
    "\n"
    "impl Cart {\n"
    "    fn is_empty(&self) -> bool {\n"
    "        let n = self.items.len();\n"
    "        let m = n;\n"
    "        m == 0\n"
    "    }\n"
    "\n"
    "    pub fn title(&self) -> String {\n"
    '        if self.is_empty() { "empty".into() } else { "pay".into() }\n'
    "    }\n"
    "}\n"
)


# [L0] Order Messages For One Source, Using The Default Config (Order Category Only)
def order_findings(source: str, path: str) -> list[str]:
    parsed = build_parsed_file(source, path, path)
    found = evaluate_parsed_file(
        parsed, DEFAULT, block_rules=canon01_layout.BLOCK_RULES, file_rules=()
    )
    return [violation.message for violation in found if violation.category == "order"]


class PropertyReadTests(unittest.TestCase):
    def test_swift_computed_property_read_is_not_an_edge(self) -> None:
        self.assertEqual(order_findings(PROPS, "Props.swift"), [])

    def test_swift_long_computed_property_read_is_not_an_edge(self) -> None:
        self.assertEqual(order_findings(ROW, "Row.swift"), [])

    def test_swift_zero_arg_accessor_is_not_an_edge(self) -> None:
        self.assertEqual(order_findings(BAG, "Bag.swift"), [])

    def test_swift_long_zero_arg_func_still_ordered(self) -> None:
        self.assertEqual(
            order_findings(LONG_BAG, "Bag.swift"),
            [
                "'label' calls 'compute' defined above it (line 2) "
                "-> move 'compute' below 'label' for top-down order."
            ],
        )

    def test_swift_one_arg_short_func_still_ordered(self) -> None:
        self.assertEqual(len(order_findings(ONE_ARG_BAG, "Bag.swift")), 1)

    def test_rust_is_empty_accessor_is_not_an_edge(self) -> None:
        self.assertEqual(order_findings(RUST_CART, "src/cart.rs"), [])

    def test_rust_accessor_with_argument_still_ordered(self) -> None:
        self.assertEqual(len(order_findings(RUST_AT, "src/cart.rs")), 1)

    def test_python_short_method_still_ordered(self) -> None:
        self.assertEqual(len(order_findings(PYTHON_RUNNER, "run.py")), 1)

    def test_accessor_at_three_line_boundary(self) -> None:
        # Three body code lines (two statements and the closing brace) is still exempt;
        # one more statement (four lines) is an ordinary call edge again.
        self.assertEqual(order_findings(SWIFT_THREE, "Bag.swift"), [])
        self.assertEqual(order_findings(RUST_THREE, "src/cart.rs"), [])
        self.assertEqual(
            order_findings(SWIFT_FOUR, "Bag.swift"),
            [
                "'label' calls 'count' defined above it (line 2) "
                "-> move 'count' below 'label' for top-down order."
            ],
        )
        self.assertEqual(
            order_findings(RUST_FOUR, "src/cart.rs"),
            [
                "'title' calls 'is_empty' defined above it (line 4) "
                "-> move 'is_empty' below 'title' for top-down order."
            ],
        )


class PropertyReadLanguageTests(unittest.TestCase):
    def test_property_read_languages_are_swift_and_rust(self) -> None:
        self.assertEqual(PROPERTY_READ_LANGUAGES, frozenset({"swift", "rust"}))
        self.assertTrue(PROPERTY_READ_LANGUAGES <= set(COMPUTED_PROPERTY_NODES))


class PropertyReadPredicateTests(unittest.TestCase):
    def test_predicate(self) -> None:
        bag = parse(BAG, "Bag.swift").blocks[0]
        domain = order_domains(bag)[1]
        exempt = property_read_keys(bag, domain.members, member_call_edges(bag, domain))
        self.assertIn(("count", 4), {(name, line) for name, line in exempt})
        long_bag = parse(LONG_BAG, "Bag.swift").blocks[0]
        domain = order_domains(long_bag)[1]
        exempt = property_read_keys(long_bag, domain.members, member_call_edges(long_bag, domain))
        self.assertEqual({name for name, _ in exempt}, set())


if __name__ == "__main__":
    unittest.main()
