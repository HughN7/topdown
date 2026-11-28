"""CANON-01/order across method domains (spec 7.0.4)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import canon01_layout
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()


def order_findings(source: str, path: str) -> list[str]:
    parsed = build_parsed_file(source, path, path)
    found = evaluate_parsed_file(
        parsed, DEFAULT, block_rules=canon01_layout.BLOCK_RULES, file_rules=()
    )
    return [violation.message for violation in found if violation.category == "order"]


class MethodDomainTests(unittest.TestCase):
    def test_python_method_order(self) -> None:
        source = (
            "class Runner:\n"
            "    def _helper(self):\n        return 1\n\n"
            "    def run(self):\n        return self._helper()\n"
        )
        self.assertEqual(len(order_findings(source, "run.py")), 1)

    def test_python_caller_first_is_clean(self) -> None:
        source = (
            "class Runner:\n"
            "    def run(self):\n        return self._helper()\n\n"
            "    def _helper(self):\n        return 1\n"
        )
        self.assertEqual(order_findings(source, "run.py"), [])

    def test_python_lifecycle_exempt(self) -> None:
        source = (
            "class Runner:\n"
            "    def __init__(self):\n        self.go()\n\n"
            "    def go(self):\n        return 1\n"
            "    def run(self):\n        return Runner()\n"
        )
        self.assertEqual(order_findings(source, "run.py"), [])

    def test_typescript_this_call(self) -> None:
        source = "class Runner {\n  helper() { return 1; }\n  run() { return this.helper(); }\n}\n"
        self.assertEqual(len(order_findings(source, "run.ts")), 1)

    def test_rust_two_impl_blocks_one_domain(self) -> None:
        source = (
            "struct A;\nimpl A {\n    fn helper(&self) {}\n}\n"
            "impl A {\n    fn run(&self) {\n        self.helper();\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)

    def test_rust_self_path_call(self) -> None:
        source = "impl A {\n    fn helper() {}\n    fn run() {\n        Self::helper();\n    }\n}\n"
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)

    def test_rust_different_types_not_one_domain(self) -> None:
        source = (
            "impl A {\n    fn helper(&self) {}\n}\n"
            "impl B {\n    fn run(&self) {\n        self.helper();\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "src/lib.rs"), [])

    def test_rust_trait_impl_exempt(self) -> None:
        source = (
            "impl Render for A {\n    fn helper(&self) {}\n"
            "    fn run(&self) {\n        self.helper();\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "src/lib.rs"), [])

    def test_swift_extension_same_domain(self) -> None:
        source = (
            "struct Box {\n    func helper() {}\n}\n"
            "extension Box {\n    func run() {\n        helper()\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "Box.swift")), 1)

    def test_swift_computed_property_read(self) -> None:
        source = (
            "struct Box {\n    var total: Int { return 1 }\n"
            "    func run() -> Int {\n        return total\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "Box.swift")), 1)

    def test_swift_protocol_extension_exempt(self) -> None:
        source = (
            "struct Box {}\nextension Box: Equatable {\n    func helper() {}\n"
            "    func run() {\n        helper()\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "Box.swift"), [])

    def test_cross_domain_ignored(self) -> None:
        source = (
            "def helper():\n    return 1\n\n\n"
            "class Runner:\n    def run(self):\n        return helper()\n"
        )
        self.assertEqual(order_findings(source, "run.py"), [])


class ScriptEntryTests(unittest.TestCase):
    def test_python_top_level_statements_make_no_edges(self) -> None:
        source = "def helper():\n    return 1\n\n\nvalue = helper()\nprint(value)\n"
        self.assertEqual(order_findings(source, "script.py"), [])

    def test_python_def_order_still_applies(self) -> None:
        source = "def helper():\n    return 1\n\n\ndef run():\n    return helper()\n"
        self.assertEqual(len(order_findings(source, "script.py")), 1)

    def test_typescript_top_level_call_makes_no_edge(self) -> None:
        source = "function helper() { return 1; }\nhelper();\n"
        self.assertEqual(order_findings(source, "script.ts"), [])


if __name__ == "__main__":
    unittest.main()
