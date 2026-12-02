"""Code hidden in any syntactic slot of a test registration is still counted by size."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import check_source

SIZE_CATEGORIES = ("fn-lines", "fn-target")
BIG_ROWS = 160
ARRAY = "[\n" + "  x(),\n" * BIG_ROWS + "]"
TYPE = "{\n" + "  a: string;\n" * BIG_ROWS + "}"
OBJECT = "{\n" + "  a: x(),\n" * BIG_ROWS + "}"
BODY = "{\n" + "  x();\n" * BIG_ROWS + "}"
CALLS = "(\n" + "  x(),\n" * BIG_ROWS + "  0)"
SMALL = "it('x', () => {});"
SLOTS = {
    "title call": f"it(name({ARRAY}), () => {{}});",
    "title template substitution": f"it(`a ${{{CALLS}}}`, () => {{}});",
    "describe title": f"describe(name({ARRAY}), () => {{}});",
    "title concatenation": f"it('a' + {CALLS}, () => {{}});",
    "options before": f"it('x', {OBJECT}, () => {{}});",
    "options after": f"it('x', () => {{}}, {OBJECT});",
    "default parameter": f"it('x', (a = {ARRAY}) => {{}});",
    "default parameter object": f"it('x', ({{ b = {CALLS} }}) => {{}});",
    "each argument": f"it.each({ARRAY})('x', () => {{}});",
    "runIf argument": f"it.runIf({CALLS})('x', () => {{}});",
    "computed modifier": f"it[{CALLS}]('x', () => {{}});",
    "comma expression after": f"it('x', () => {{}}), {CALLS};",
    "comma expression before": f"({CALLS}, it('x', () => {{}}));",
    "spread": f"it('x', () => {{}}, ...{ARRAY});",
    "tagged template": f"it.each`\n${{{CALLS}}}`('x', () => {{}});",
    "wrapper callee": f"wrap({CALLS})('x', () => {{}});",
    "wrapper call": f"withRetry({CALLS}, it('x', () => {{}}));",
    "type argument": f"it<{TYPE}>('x', () => {{}});",
    "return type": f"it('x', (): {TYPE} => {{}});",
    "trailing argument": f"it('x', () => {{}}, {CALLS});",
    "number then code": f"it('x', () => {{}}, 5, {CALLS});",
    "neighbour after": f"{SMALL} const f = () => {BODY};",
    "neighbour before": f"const f = () => {BODY}; {SMALL}",
    "neighbour between": f"{SMALL} const f = () => {BODY}; it('y', () => {{}});",
    "statement after close": f"it('x', () => {{\n  y();\n}}); {CALLS};",
    "single parameter default": f"it('x', async ({{ page = {CALLS} }}) => {{}});",
}


def _size(source: str) -> list[Violation]:
    return [v for v in check_source(source, "src/a.test.ts") if v.category in SIZE_CATEGORIES]


class SlotTests(unittest.TestCase):
    def test_160_lines_in_every_slot_still_produce_a_size_finding(self) -> None:
        for name, statement in SLOTS.items():
            for wrapped in (statement, f"describe('d', () => {{\n{statement}\n}});"):
                with self.subTest(slot=name, wrapped=wrapped is not statement):
                    self.assertTrue(_size(wrapped), "hidden code: no size finding")

    def test_plain_scaffolding_stays_hidden_from_the_container(self) -> None:
        shapes = (
            "it('t{i}', async ({{ page }}) => {{\n{rows}}}, 10000);\n",
            "it.skip.each(rows)('t{i}', function (row) {{\n{rows}}});\n",
            "test(`t{i}`, async () => {{\n{rows}}});\n",
        )
        for shape in shapes:
            rows = "    x();\n" * 30
            body = "".join(shape.format(i=i, rows=rows) for i in range(8))
            with self.subTest(shape=shape):
                self.assertEqual(_size(f"describe('d', () => {{\n{body}}});\n"), [])


class NeighbourSymbolTests(unittest.TestCase):
    def test_big_function_beside_a_small_it_does_not_carry_the_tests_symbol(self) -> None:
        source = f"it('x', () => {{}}); const f = () => {BODY};\n"
        symbols = {v.symbol for v in _size(source)}
        self.assertTrue(symbols)
        self.assertNotIn("[test] x", symbols)

    def test_big_it_beside_a_small_function_keeps_its_own_symbol(self) -> None:
        source = f"const f = () => {{}}; it('x', () => {BODY});\n"
        self.assertEqual({v.symbol for v in _size(source)}, {"[test] x"})

    def test_shared_line_keeps_the_old_name_for_version_2_baselines(self) -> None:
        source = f"test.for(xs.map((i) => i))('t', async () => {BODY});\n"
        found = _size(source)
        self.assertEqual({(v.symbol, v.legacy_symbol) for v in found}, {("[test] t", "<module>#1")})


if __name__ == "__main__":
    unittest.main()
