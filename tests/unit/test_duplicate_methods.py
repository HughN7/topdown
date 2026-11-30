"""Task M2.2: duplicate-leaf and duplicate-function include type members (audit I8)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.rule_table import ROWS_BY_KEY
from topdown.core.rules.llm08_crossfile import duplicate_function_findings

from ._oracle import check_source, parse

SWIFT_BODY = (
    "    func {n}(a: Int, b: Int) -> Int {{\n"
    "        var {v} = 0\n"
    "        {v} += a\n"
    "        {v} += b\n"
    "        {v} *= 2\n"
    "        {v} -= 1\n"
    "{extra}"
    "        print({v})\n"
    "        return {v}\n"
    "    }}\n"
)
SWIFT_ONE = SWIFT_BODY.format(n="one", v="total", extra="")
SWIFT_TWO = SWIFT_BODY.format(n="two", v="sum", extra="")
SEVEN_PARAMS = "alpha, beta, gamma, delta, eps, zeta, eta"
PY_COPY = (
    "def fn_{n}(" + SEVEN_PARAMS + "):\n"
    "    total = 0\n"
    "    total += alpha\n"
    "    total += beta\n"
    "    total *= 2\n"
    "    total -= 1\n"
    "    total += gamma\n"
    "    return total\n"
)


# [L0] (Line, Category) Of LLM-08 Findings
def dup_lines(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path)
    return [(v.line, v.category) for v in found if v.rule == "LLM-08"]


class DuplicateMethodTests(unittest.TestCase):
    def test_swift_struct_methods_duplicate(self) -> None:
        source = "struct DupM {\n" + SWIFT_ONE + SWIFT_TWO + "}\n"
        self.assertEqual(dup_lines(source, "DupM.swift"), [(11, "duplicate-leaf")])

    def test_rust_impl_methods_duplicate(self) -> None:
        body = (
            "    fn {n}(&self, a: i32, b: i32) -> i32 {{\n"
            "        let mut total = 0;\n"
            "        total += a;\n"
            "        total += b;\n"
            "        total *= 2;\n"
            "        total -= 1;\n"
            '        println!("{{}}", total);\n'
            "        total\n"
            "    }}\n"
        )
        source = "struct D;\nimpl D {\n" + body.format(n="one") + body.format(n="two") + "}\n"
        self.assertEqual(dup_lines(source, "dupm.rs"), [(12, "duplicate-leaf")])

    def test_method_calling_a_sibling_is_not_a_leaf(self) -> None:
        one = SWIFT_BODY.format(n="one", v="total", extra="        log(total)\n")
        two = SWIFT_BODY.format(n="two", v="sum", extra="        log(sum)\n")
        source = "struct DupM {\n" + one + two + "    func log(_ value: Int) {}\n}\n"
        self.assertEqual(dup_lines(source, "DupM.swift"), [])

    def test_free_function_duplicates_still_flagged(self) -> None:
        def dedent(text: str) -> str:
            return "".join(line[4:] + "\n" for line in text.splitlines())

        source = dedent(SWIFT_ONE) + dedent(SWIFT_TWO)
        self.assertEqual(dup_lines(source, "free.swift"), [(10, "duplicate-leaf")])

    def test_three_copy_family_is_caught_by_duplicates(self) -> None:
        source = "".join(PY_COPY.format(n=name) for name in "abc") + 'TABLE = {"a": fn_a}\n'
        lines = dup_lines(source, "table.py")
        starts = [1 + 8 * idx for idx in range(3)]
        self.assertEqual(lines, [(starts[1], "duplicate-leaf"), (starts[2], "duplicate-leaf")])


class CrossFileMethodTests(unittest.TestCase):
    def test_methods_duplicate_across_files(self) -> None:
        pa = parse("struct A {\n" + SWIFT_ONE + "}\n", "A.swift")
        pb = parse("struct B {\n" + SWIFT_TWO + "}\n", "B.swift")
        found = duplicate_function_findings([pa, pb], TopdownConfig())
        self.assertEqual(
            [(v.path, v.line, v.category) for v in found], [("B.swift", 2, "duplicate-function")]
        )


class RowTextTests(unittest.TestCase):
    def test_scope_text_mentions_methods(self) -> None:
        for key in ("LLM-08/duplicate-leaf", "LLM-08/duplicate-function"):
            self.assertIn("methods", ROWS_BY_KEY[key].scope)


if __name__ == "__main__":
    unittest.main()
