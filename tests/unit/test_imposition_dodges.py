"""Task 0.29 P1-P4: every reviewer dodge probe flags (or warns) instead of silencing a block rule.

Probes come from phase0-opus-review-rules items 1-5 and phase0-fable-advisory item 1: a throwaway
`_keep = fn`, a same-named parameter, three copies of one parameter list, an out-of-file protocol,
a framework-looking user type, and a Python override that widens its base.
"""

from __future__ import annotations

import time
import unittest

from topdown.core.models import Violation
from topdown.core.roles.imposed_signatures import Imposition, imposition_of

from ._oracle import check_source, parse

SEVEN_PARAMS = "alpha, beta, gamma, delta, eps, zeta, eta"
PY_HANDLE = f"def handle({SEVEN_PARAMS}):\n    return alpha\n"
LIMIT_BUDGET_SECONDS = 1.5
BIG_FILE_FUNCTIONS = 2000


# [L0] Arity Findings For One Source
def arity_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "arity")]


# [L0] Escape-Bag Findings For One Source
def escape_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path)
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "escape-bag")]


# [L0] Lines Of The Findings That Block
def blocking_lines(found: list[Violation]) -> list[int]:
    return [entry.line for entry in found if entry.level == "block"]


# [L0] Lines Of The Findings That Only Warn
def warning_lines(found: list[Violation]) -> list[int]:
    return [entry.line for entry in found if entry.level == "warn"]


class CallbackEvidenceTests(unittest.TestCase):
    def test_throwaway_assignment_does_not_exempt(self) -> None:
        source = PY_HANDLE + "_keep = handle\n"
        self.assertEqual(blocking_lines(arity_of(source, "keep.py")), [1])

    def test_same_named_parameter_does_not_exempt(self) -> None:
        source = PY_HANDLE + "\ndef other(handle):\n    print(handle)\n"
        self.assertEqual(blocking_lines(arity_of(source, "shadow.py")), [1])

    def test_same_named_local_does_not_exempt(self) -> None:
        source = PY_HANDLE + "\ndef other():\n    handle = 1\n    print(handle)\n"
        self.assertEqual(blocking_lines(arity_of(source, "local.py")), [1])

    def test_unrelated_member_read_does_not_exempt(self) -> None:
        source = (
            f"def total({SEVEN_PARAMS}):\n    return alpha\n\n"
            "def use(order):\n    amount = order.total\n    show(order.total)\n"
        )
        self.assertEqual(blocking_lines(arity_of(source, "member.py")), [1])

    def test_function_passed_as_argument_warns(self) -> None:
        found = arity_of(PY_HANDLE + "\nregister(handle)\n", "register.py")
        self.assertEqual(warning_lines(found), [1])
        self.assertEqual(blocking_lines(found), [])

    def test_rust_register_argument_warns_instead_of_silencing(self) -> None:
        source = (
            "pub fn build_report(title: &str, owner: &str, region: &str, year: i32, month: i32, "
            "day: i32, flag: bool) -> String {\n"
            '    format!("{title}{owner}{region}{year}{month}{day}{flag}")\n'
            "}\n\n"
            "pub fn run() {\n    register(build_report);\n}\n"
        )
        found = arity_of(source, "k7.rs")
        self.assertEqual(warning_lines(found), [1])
        self.assertEqual(blocking_lines(found), [])

    def test_python_handler_table_warns(self) -> None:
        found = arity_of(PY_HANDLE + 'HANDLERS = {"report": handle}\n', "table.py")
        self.assertEqual(warning_lines(found), [1])
        self.assertEqual(blocking_lines(found), [])

    def test_callback_reference_resolution_state(self) -> None:
        block = parse(PY_HANDLE + "\nregister(handle)\n", "r.py").blocks[0]
        entry = block.top_functions[0]
        self.assertIs(imposition_of(block, entry.node), Imposition.UNRESOLVED)

    def test_escape_bag_callback_warns(self) -> None:
        source = (
            "from typing import Any\n\ndef hook(payload: Any) -> None:\n    return None\n\n"
            "register(hook)\n"
        )
        found = escape_of(source, "hook.py")
        self.assertEqual(warning_lines(found), [3])
        self.assertEqual(blocking_lines(found), [])

    def test_typescript_plain_assignment_does_not_exempt(self) -> None:
        source = (
            "function build(a: number, b: number, c: number, d: number, e: number): void {}\n"
            "const keep = build;\n"
        )
        self.assertEqual(blocking_lines(arity_of(source, "keep.ts")), [1])

    def test_swift_argument_and_table_warn_and_plain_binding_blocks(self) -> None:
        swift_fn = "func handler(a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int) {}\n"
        for tail in ("register(handler)\n", "let table = [handler]\n"):
            found = arity_of(swift_fn + tail, "table.swift")
            self.assertEqual(warning_lines(found), [1])
            self.assertEqual(blocking_lines(found), [])
        self.assertEqual(
            blocking_lines(arity_of(swift_fn + "let keep = handler\n", "k.swift")), [1]
        )


class SignatureFamilyEvidenceTests(unittest.TestCase):
    def test_three_copies_of_one_list_without_a_table_all_flag(self) -> None:
        source = "".join(f"def {name}({SEVEN_PARAMS}):\n    return alpha\n" for name in "abc")
        self.assertEqual(blocking_lines(arity_of(source, "copies.py")), [1, 3, 5])

    def test_three_copies_with_a_table_entry_warn(self) -> None:
        source = "".join(f"def fn_{name}({SEVEN_PARAMS}):\n    return alpha\n" for name in "abc")
        found = arity_of(source + 'TABLE = {"a": fn_a}\n', "table.py")
        self.assertEqual(warning_lines(found), [1, 3, 5])
        self.assertEqual(blocking_lines(found), [])

    def test_stub_family_dodge_warns_in_every_language(self) -> None:
        sevens = {
            "python": ("mod.py", "def {n}(a, b, c, d, e, f, g):\n    return 0\n", "T = [h2]\n"),
            "rust": (
                "mod.rs",
                "fn {n}(a: i32, b: i32, c: i32, d: i32, e: i32, f: i32, g: i32) {{}}\n",
                "fn run() {{\n    register(h2);\n}}\n",
            ),
            "typescript": (
                "mod.ts",
                "function {n}(a: number, b: number, c: number, d: number, e: number, "
                "f: number, g: number): void {{}}\n",
                "export const H = [h2];\n",
            ),
            "go": (
                "mod.go",
                "func {n}(a, b, c, d, e, f, g int) {{}}\n",
                "var t = []func(int, int, int, int, int, int, int){{h2}}\n",
            ),
            "swift": (
                "mod.swift",
                "func {n}(a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int) {{}}\n",
                "register(h2)\n",
            ),
        }
        for language, (path, template, tail) in sevens.items():
            header = "package mod\n\n" if language == "go" else ""
            body = "".join(template.format(n=name) for name in ("handle", "h2", "h3"))
            found = arity_of(header + body + tail.replace("{{", "{").replace("}}", "}"), path)
            with self.subTest(language=language):
                self.assertEqual(blocking_lines(found), [])
                self.assertEqual(len(warning_lines(found)), 3)

    def test_escape_bag_copies_without_a_table_all_flag(self) -> None:
        source = "from typing import Any\n" + "".join(
            f"def fn_{name}(first1: Any, second2: int) -> None:\n    return None\n"
            for name in "abc"
        )
        self.assertEqual(blocking_lines(escape_of(source, "bag.py")), [2, 4, 6])

    def test_siblings_in_different_containers_are_not_a_family(self) -> None:
        source = (
            f"def fn_a({SEVEN_PARAMS}):\n    return alpha\n\n"
            f"class Left:\n    def fn_b(self, {SEVEN_PARAMS}):\n        return alpha\n\n"
            f"class Right:\n    def fn_c(self, {SEVEN_PARAMS}):\n        return alpha\n\n"
            'TABLE = {"a": fn_a}\n'
        )
        self.assertEqual(blocking_lines(arity_of(source, "split.py")), [5, 9])

    def test_swift_functions_in_two_extensions_are_not_one_family(self) -> None:
        params = "a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int"
        source = (
            f"func run({params}) {{}}\n"
            f"extension Foo {{\n    func one({params}) {{}}\n}}\n"
            f"extension Bar {{\n    func two({params}) {{}}\n}}\n"
            "register(run)\n"
        )
        self.assertEqual(blocking_lines(arity_of(source, "fam.swift")), [3, 6])

    def test_family_index_is_linear_in_file_size(self) -> None:
        body = "".join(
            f"def fn_{index}({SEVEN_PARAMS}):\n    return alpha\n"
            for index in range(BIG_FILE_FUNCTIONS)
        )
        block = parse(body, "big.py").blocks[0]
        started = time.perf_counter()
        for entry in (*block.top_functions, *block.member_functions):
            imposition_of(block, entry.node)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, LIMIT_BUDGET_SECONDS)


SWIFT_WIDE = (
    "alpha: Int, beta: Int, gamma: Int, delta: Int, eps: Int, zeta: Int, eta: Int, theta: Int"
)


class UnresolvedSupertypeTests(unittest.TestCase):
    def test_out_of_file_conformance_warns_instead_of_silencing(self) -> None:
        method = f"    func build({SWIFT_WIDE}) -> Int {{ return alpha }}\n"
        found = arity_of("extension Foo: Renderable {\n" + method + "}\n", "Foo.swift")
        self.assertEqual(warning_lines(found), [2])
        self.assertEqual(blocking_lines(found), [])

    def test_out_of_file_conformance_escape_bag_warns(self) -> None:
        source = "extension Foo: Renderable {\n    func build(payload: [String: Any]) {}\n}\n"
        found = escape_of(source, "Foo.swift")
        self.assertEqual(warning_lines(found), [2])
        self.assertEqual(blocking_lines(found), [])

    def test_bare_extension_still_blocks(self) -> None:
        source = f"extension Foo {{\n    func build({SWIFT_WIDE}) -> Int {{ return alpha }}\n}}\n"
        self.assertEqual(blocking_lines(arity_of(source, "Foo.swift")), [2])

    def test_user_type_with_framework_looking_prefix_warns_only(self) -> None:
        source = f"class AppRouter: UIRouterBase {{\n    func route({SWIFT_WIDE}) {{}}\n}}\n"
        found = arity_of(source, "AppRouter.swift")
        self.assertEqual(warning_lines(found), [2])
        self.assertEqual(blocking_lines(found), [])

    def test_typescript_out_of_file_interface_warns(self) -> None:
        source = (
            "export class Store implements Remote {\n"
            "  load(key: any): any {\n"
            "    return key;\n"
            "  }\n"
            "}\n"
        )
        found = escape_of(source, "store.ts")
        self.assertEqual(blocking_lines(found), [])
        # The `any` parameter and the `any` return type share line 2: one warning for both.
        self.assertEqual(warning_lines(found), [2])

    def test_resolution_states(self) -> None:
        source = "class Router: UIRouterBase {\n    func route() {}\n}\n"
        block = parse(source, "Router.swift").blocks[0]
        entry = block.member_functions[0]
        self.assertIs(imposition_of(block, entry.node), Imposition.UNRESOLVED)


class PythonOverrideWideningTests(unittest.TestCase):
    BASE = "class Base:\n    def run(self):\n        raise NotImplementedError\n\n"

    def test_override_that_widens_the_base_flags(self) -> None:
        source = (
            self.BASE
            + f"class Job(Base):\n    def run(self, {SEVEN_PARAMS}):\n        return alpha\n"
        )
        self.assertEqual(blocking_lines(arity_of(source, "job.py")), [6])

    def test_override_with_the_base_signature_stays_exempt(self) -> None:
        wide = f"class Base:\n    def run(self, {SEVEN_PARAMS}):\n        return alpha\n\n"
        source = (
            wide + f"class Job(Base):\n    def run(self, {SEVEN_PARAMS}):\n        return beta\n"
        )
        self.assertEqual(blocking_lines(arity_of(source, "job.py")), [2])


if __name__ == "__main__":
    unittest.main()
