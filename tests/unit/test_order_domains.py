"""CANON-01/order across method domains (spec 7.0.4)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import canon01_layout
from topdown.core.rules.canon01_order import ORDER_MESSAGES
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
            "struct A;\nimpl A {\n    fn helper(&self, n: u32) {}\n}\n"
            "impl A {\n    fn run(&self) {\n        self.helper(1);\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)

    def test_rust_self_path_call(self) -> None:
        source = (
            "impl A {\n    fn helper(n: u32) {}\n    fn run() {\n"
            "        Self::helper(1);\n    }\n}\n"
        )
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
            "struct Box {\n    func helper(_ n: Int) {}\n}\n"
            "extension Box {\n    func run() {\n        helper(1)\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "Box.swift")), 1)

    def test_swift_computed_property_read_creates_no_edge(self) -> None:
        source = (
            "struct Box {\n    var total: Int { return 1 }\n"
            "    func run() -> Int {\n        return total\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "Box.swift"), [])

    def test_swift_operator_callee_creates_order_edge(self) -> None:
        # `label + format(n)` is a call of `format`: the callee sitting above its caller is flagged
        source = (
            "struct Box {\n    func format(_ n: Int) -> String {\n        return String(n)\n"
            "    }\n\n"
            '    func title(_ n: Int) -> String {\n        let label = "x"\n'
            "        return label + format(n)\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "Box.swift")), 1)

    def test_swift_nil_coalescing_and_prefix_callee_create_order_edges(self) -> None:
        for expression in ("cached ?? format(n)", "-format(n)"):
            with self.subTest(expression=expression):
                source = (
                    "struct Box {\n    func format(_ n: Int) -> Int {\n        return n\n"
                    "    }\n\n"
                    "    func title(_ n: Int, cached: Int) -> Int {\n"
                    f"        return {expression}\n    }}\n}}\n"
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


class SameNameOverloadTests(unittest.TestCase):
    def test_swift_overload_calling_overload_above_exempt(self) -> None:
        source = (
            "struct Box {\n"
            "    func scale(_ value: Int) -> Int {\n        return value * 2\n    }\n"
            "    func scale(_ value: Int, by factor: Int) -> Int {\n"
            "        return scale(value) * factor\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "Box.swift"), [])

    def test_swift_self_qualified_overload_call_exempt(self) -> None:
        source = (
            "struct Box {\n"
            "    func scale(_ value: Int) -> Int {\n        return value * 2\n    }\n"
            "    func scale(_ value: Int, by factor: Int) -> Int {\n"
            "        return self.scale(value) * factor\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "Box.swift"), [])

    def test_swift_top_level_overload_exempt(self) -> None:
        source = (
            "func scale(_ value: Int) -> Int {\n    return value * 2\n}\n\n"
            "func scale(_ value: Int, by factor: Int) -> Int {\n"
            "    return scale(value) * factor\n}\n"
        )
        self.assertEqual(order_findings(source, "Box.swift"), [])

    def test_plain_violation_beside_overloads_still_flags(self) -> None:
        source = (
            "struct Box {\n"
            "    func double(_ value: Int) -> Int {\n        return value * 2\n    }\n"
            "    func scale(_ value: Int) -> Int {\n        return double(value)\n    }\n"
            "    func scale(_ value: Int, by factor: Int) -> Int {\n"
            "        return scale(value) * factor\n    }\n}\n"
        )
        messages = order_findings(source, "Box.swift")
        self.assertEqual(len(messages), 1)
        self.assertEqual(
            messages[0],
            ORDER_MESSAGES["callers-first"].format(name="scale", callee="double", line=2),
        )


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

    def test_script_entry_no_edge(self) -> None:
        source = (
            "def main():\n    helper()\n\n\n"
            "def helper():\n    return 1\n\n\n"
            'if __name__ == "__main__":\n    main()\n'
        )
        self.assertEqual(order_findings(source, "script.py"), [])

    def test_helper_above_main_still_flagged(self) -> None:
        source = (
            "def helper():\n    return 1\n\n\n"
            "def main():\n    helper()\n\n\n"
            'if __name__ == "__main__":\n    main()\n'
        )
        self.assertEqual(len(order_findings(source, "script.py")), 1)


class LifecycleHeadTests(unittest.TestCase):
    def test_new_not_target(self) -> None:
        source = (
            "struct Widget;\nimpl Widget {\n    fn new() -> Self {\n        Widget\n    }\n"
            "    fn run(&self) {\n        Self::new();\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "src/lib.rs"), [])

    def test_constructor_head_not_target(self) -> None:
        source = (
            "struct Widget;\nimpl Widget {\n    fn build() -> Self {\n        Widget\n    }\n"
            "    fn run(&self) {\n        Self::build();\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "src/lib.rs"), [])

    def test_self_returning_method_with_receiver_not_exempt(self) -> None:
        source = (
            "struct Widget;\nimpl Widget {\n    fn helper(&self, n: u32) -> Self {\n"
            "        Widget\n    }\n"
            "    fn run(&self) {\n        self.helper(1);\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)

    def test_typed_self_receiver_is_not_a_constructor(self) -> None:
        source = (
            "struct Widget;\nimpl Widget {\n    fn wrap(self: Box<Self>, n: u32) -> Self {\n"
            "        *self\n    }\n    fn run(&self) {\n        self.wrap(1);\n    }\n}\n"
        )
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)


class RecursionTests(unittest.TestCase):
    def test_mutual_recursion_ok(self) -> None:
        source = (
            "class Runner:\n"
            "    def pong(self):\n        return self.ping()\n\n"
            "    def ping(self):\n        return self.pong()\n"
        )
        self.assertEqual(order_findings(source, "run.py"), [])

    def test_mutual_recursion_free_functions_ok(self) -> None:
        source = "def pong():\n    return ping()\n\n\ndef ping():\n    return pong()\n"
        self.assertEqual(order_findings(source, "run.py"), [])


class DomainExemptionTests(unittest.TestCase):
    def test_cfg_test_mod_exempt(self) -> None:
        source = (
            "#[cfg(test)]\nmod tests {\n    struct Fixture;\n    impl Fixture {\n"
            "        fn helper(&self) {}\n        fn run(&self) {\n"
            "            self.helper();\n        }\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "src/lib.rs"), [])

    def test_swift_test_member_does_not_exempt_type(self) -> None:
        source = (
            "struct Widget {\n    func helper(_ n: Int) {}\n"
            "    func run() {\n        helper(1)\n    }\n}\n"
            "extension Widget {\n    @Test func checks() {}\n}\n"
        )
        self.assertEqual(len(order_findings(source, "Widget.swift")), 1)

    def test_swift_xctest_class_exempt(self) -> None:
        source = (
            "class WidgetChecks: XCTestCase {\n    func helper() {}\n"
            "    func run() {\n        helper()\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "Widget.swift"), [])

    def test_swift_suite_type_exempt(self) -> None:
        source = (
            "@Suite struct WidgetChecks {\n    func helper() {}\n"
            "    func run() {\n        helper()\n    }\n}\n"
        )
        self.assertEqual(order_findings(source, "Widget.swift"), [])

    def test_rust_cfg_test_member_does_not_exempt_type(self) -> None:
        source = (
            "struct Widget;\nimpl Widget {\n    fn helper(&self, n: u32) {}\n"
            "    fn run(&self) {\n        self.helper(1);\n    }\n"
            "    #[cfg(test)]\n    fn fixture(&self) {}\n}\n"
        )
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)

    def test_rust_cfg_test_impl_does_not_exempt_type(self) -> None:
        source = (
            "struct Widget;\nimpl Widget {\n    fn helper(&self, n: u32) {}\n"
            "    fn run(&self) {\n        self.helper(1);\n    }\n}\n"
            "#[cfg(test)]\nimpl Widget {\n    fn make_fixture(&self) {}\n}\n"
        )
        self.assertEqual(len(order_findings(source, "src/lib.rs")), 1)

    def test_swift_plain_domain_still_flagged(self) -> None:
        source = (
            "struct Widget {\n    func helper(_ n: Int) {}\n"
            "    func run() {\n        helper(1)\n    }\n}\n"
            "extension Widget {\n    func checks() {}\n}\n"
        )
        self.assertEqual(len(order_findings(source, "Widget.swift")), 1)

    def test_test_path_method_domain_exempt(self) -> None:
        source = (
            "class Runner:\n    def helper(self):\n        return 1\n\n"
            "    def run(self):\n        return self.helper()\n"
        )
        self.assertEqual(order_findings(source, "tests/test_runner.py"), [])

    def test_test_path_free_functions_still_flagged(self) -> None:
        source = "def helper():\n    return 1\n\n\ndef run():\n    return helper()\n"
        self.assertEqual(len(order_findings(source, "tests/test_runner.py")), 1)


if __name__ == "__main__":
    unittest.main()
