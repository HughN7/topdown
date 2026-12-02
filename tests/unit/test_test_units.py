"""Test registrations (describe/it/hooks) are size units with stable title symbols."""

from __future__ import annotations

import unittest

from topdown.core.ir.registration_units import title_symbol
from topdown.core.ir.unit_symbols import unit_spans
from topdown.core.models import Violation
from topdown.core.rules.registration_lines import registration_lines

from ._oracle import check_source, parse

SIZE_CATEGORIES = ("fn-lines", "fn-target")
TEST_PATH = "src/a.test.ts"


def _size(source: str, path: str = TEST_PATH) -> list[Violation]:
    return [v for v in check_source(source, path) if v.category in SIZE_CATEGORIES]


def _symbols(source: str, path: str = TEST_PATH) -> list[str]:
    return [span.symbol for span in unit_spans(parse(source, path).blocks[0])]


def _its(count: int, body: int, indent: str = " ") -> str:
    return "".join(
        f"{indent}it('t{i}', () => {{\n" + f"{indent}  x();\n" * body + f"{indent}}});\n"
        for i in range(count)
    )


class RegistrationSizeTests(unittest.TestCase):
    def test_each_it_is_its_own_unit_no_module_summing(self) -> None:
        source = "describe('a', () => {\n" + _its(8, 30) + "});\n"
        self.assertEqual([v for v in _size(source) if "<module>" in v.message], [])
        self.assertEqual(_size(source), [])  # eight 30-line tests sum to 240 lines; none is big

    def test_describe_body_excludes_nested_registrations(self) -> None:
        inner = "    it('x', () => {\n      y();\n    });\n" * 40
        source = "describe('a', () => {\n  describe('b', () => {\n" + inner + "  });\n});\n"
        self.assertEqual(
            [v for v in _size(source) if "'a'" in v.message or "'a / b'" in v.message], []
        )

    def test_200_line_helper_inside_describe_still_counted(self) -> None:
        source = (
            "describe('a', () => {\n  function helper() {\n"
            + "    work();\n" * 200
            + "  }\n  it('x', () => { helper(); });\n});\n"
        )
        found = [v for v in _size(source) if v.category == "fn-lines"]
        self.assertEqual(len(found), 1)
        self.assertGreaterEqual(found[0].measure or 0, 200)
        self.assertIn("'[test] a'", found[0].message)

    def test_loop_registrations_are_recognised_small_ones_do_not_sum(self) -> None:
        source = "for (const c of cases) {\n" + _its(40, 4, "  ") + "}\n"
        self.assertEqual(_size(source), [])

    def test_big_it_in_a_loop_is_one_finding_of_its_own(self) -> None:
        source = (
            "for (const c of cases) {\n  it('big', () => {\n" + "    work();\n" * 160 + "  });\n}\n"
        )
        found = [v for v in _size(source) if v.category == "fn-lines"]
        self.assertEqual([v.symbol for v in found], ["[test] big"])
        self.assertEqual(found[0].line, 2)

    def test_unrecognised_call_stays_counted(self) -> None:
        source = "register('a', () => {\n" + "  work();\n" * 160 + "});\n"
        found = [v for v in _size(source) if v.category == "fn-lines"]
        self.assertEqual([(v.symbol, v.legacy_symbol) for v in found], [("<module>", "<module>#1")])

    def test_non_test_file_unchanged(self) -> None:
        source = "describe('a', () => {\n" + _its(8, 30) + "});\n"
        self.assertEqual(
            _symbols(source, "src/a.ts"),
            [
                "<module>#1",
                "<module>#1#1",
                "<module>#1#2",
                "<module>#1#3",
                "<module>#1#4",
                "<module>#1#5",
                "<module>#1#6",
                "<module>#1#7",
                "<module>#1#8",
            ],
        )

    def test_python_and_rust_untouched(self) -> None:
        python = "def test_a():\n    it('x', lambda: 1)\n"
        self.assertEqual(_symbols(python, "tests/test_a.py"), ["test_a", "test_a#1"])
        rust = "#[test]\nfn describe() {\n    it();\n}\n"
        self.assertEqual(_symbols(rust, "src/a_test.rs"), ["describe"])

    def test_every_counted_line_is_in_some_unit(self) -> None:
        source = (
            "import x from 'y';\nbeforeEach(() => {\n  a();\n});\n"
            "describe('d', () => {\n  const k = 1;\n  it('t', () => {\n    b();\n    c();\n  });\n"
            "  helper();\n});\ntopLevel();\n"
        )
        owned = {
            unit.symbol: set(lines)
            for unit, lines in registration_lines(parse(source, TEST_PATH).blocks[0])[0]
        }
        self.assertEqual(
            owned,
            {"[test] beforeEach": {3, 4}, "[test] d": {6, 11, 12}, "[test] d / t": {8, 9, 10}},
        )  # lines 1 and 13 stay with the module; scaffolding of nested calls counts for no parent


class TitleSymbolTests(unittest.TestCase):
    def test_nested_describes_title_path(self) -> None:
        source = (
            "describe('a', () => {\n  describe('b', () => {\n"
            "    it('x', () => { y(); });\n  });\n});\n"
        )
        self.assertEqual(_symbols(source), ["[test] a", "[test] a / b", "[test] a / b / x"])

    def test_forged_titles_cannot_collide(self) -> None:
        self.assertNotEqual(title_symbol(("a / b",), "c", 1), title_symbol(("a",), "b / c", 1))
        self.assertEqual(title_symbol((), "x/y~z#1", 1), r"[test] x\/y\~z\#1")

    def test_whitespace_is_normalised(self) -> None:
        self.assertEqual(title_symbol((), "  a \n  b ", 1), "[test] a b")

    def test_duplicate_titles_get_sibling_ordinal(self) -> None:
        source = (
            "describe('d', () => {\n  it('t', () => { a(); });\n  it('t', () => { b(); });\n});\n"
            "describe('e', () => {\n  it('t', () => { a(); });\n});\n"
        )
        self.assertEqual(
            _symbols(source),
            ["[test] d", "[test] d / t", "[test] d / t~2", "[test] e", "[test] e / t"],
        )

    def test_template_title_falls_back_and_says_unstable(self) -> None:
        source = (
            "describe('d', () => {\n  it(`t ${i}`, () => {\n" + "    w();\n" * 160 + "  });\n});\n"
        )
        self.assertEqual(_symbols(source), ["[test] d", "[test] d#1"])
        found = [v for v in _size(source) if v.category == "fn-lines"]
        self.assertEqual([v.symbol for v in found], ["[test] d#1"])
        self.assertIn("unstable id: #1 can shift", found[0].message)

    def test_inserting_a_test_above_changes_no_symbol(self) -> None:
        base = (
            "describe('d', () => {\n  it('a', () => { a(); });\n  it('b', () => { b(); });\n});\n"
        )
        more = base.replace(
            "describe('d', () => {\n", "describe('d', () => {\n  it('new', () => { n(); });\n"
        )
        before, after = _symbols(base), _symbols(more)
        self.assertEqual(before, ["[test] d", "[test] d / a", "[test] d / b"])
        self.assertEqual(sorted(after), sorted([*before, "[test] d / new"]))

    def test_hooks_are_named_by_hook(self) -> None:
        source = (
            "beforeEach(() => { a(); });\ndescribe('d', () => {\n"
            "  afterAll(async () => { b(); });\n});\n"
        )
        self.assertEqual(_symbols(source), ["[test] beforeEach", "[test] d", "[test] d / afterAll"])

    def test_each_skip_only_forms_are_registrations(self) -> None:
        source = (
            "describe.each([1])('r %i', (n) => {\n  it.skip('s', () => { a(); });\n"
            "  test.concurrent.only('c', async () => { b(); });\n"
            "  it.each`a`('t %s', () => { c(); });\n});\n"
        )
        self.assertEqual(
            _symbols(source),
            ["[test] r %i", "[test] r %i / s", "[test] r %i / c", "[test] r %i / t %s"],
        )

    def test_nested_closure_keeps_old_numbering_under_legacy(self) -> None:
        source = (
            "describe('a', () => {\n  it('x', () => {\n    const f = () => { z(); };\n"
            "    run(() => 1);\n  });\n});\n"
        )
        spans = unit_spans(parse(source, TEST_PATH).blocks[0])
        self.assertEqual(
            [(s.symbol, s.legacy_symbol) for s in spans],
            [
                ("[test] a", "<module>#1"),
                ("[test] a / x", "<module>#1#1"),
                ("[test] a / x.f", "<module>#1#1.f"),
                ("[test] a / x#1", "<module>#1#1#1"),
            ],
        )

    def test_finding_symbol_and_legacy_are_attached(self) -> None:
        source = "describe('a', () => {\n  it('x', () => {\n" + "    w();\n" * 160 + "  });\n});\n"
        found = [v for v in _size(source) if v.category == "fn-lines"]
        self.assertEqual(
            [(v.symbol, v.legacy_symbol) for v in found], [("[test] a / x", "<module>#1#1")]
        )

    def test_other_findings_outside_callbacks_keep_old_symbols(self) -> None:
        source = (
            "describe('a', () => {\n  it('x', () => { y(); });\n});\n"
            "const late = () => { z(); };\nrun(() => { z(); });\n"
        )
        symbols = _symbols(source)
        self.assertEqual(symbols, ["[test] a", "[test] a / x", "late", "<module>#2"])

    def test_svelte_script_test_file_uses_titles(self) -> None:
        source = (
            "<script>\n  describe('a', () => {\n    it('x', () => { y(); });\n  });\n</script>\n"
        )
        self.assertEqual(_symbols(source, "src/a.test.svelte"), ["[test] a", "[test] a / x"])

    def test_named_function_callback_gets_title_symbol_and_old_legacy(self) -> None:
        source = "describe('a', function named() {\n  it('x', function () { y(); });\n});\n"
        spans = unit_spans(parse(source, TEST_PATH).blocks[0])
        self.assertEqual(
            [(s.symbol, s.legacy_symbol) for s in spans],
            [("[test] a", "named"), ("[test] a / x", "named#1")],
        )

    def test_exotic_titles_stay_distinct(self) -> None:
        source = (
            "describe('a/b', () => { it('c', () => { w(); }); });\n"
            "describe('a', () => { it('b/c', () => { w(); }); });\n"
            "describe(`t ${n}`, () => { it('`x`', () => { w(); }); });\n"
        )
        symbols = _symbols(source)
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertIn(r"[test] a\/b / c", symbols)
        self.assertIn("[test] <module>#1 / `x`", symbols)


if __name__ == "__main__":
    unittest.main()
