"""Review fixes for test-callback units: one test-file decision, unique symbols, own lines."""

from __future__ import annotations

import unittest

from topdown.core.ir.unit_symbols import unit_spans
from topdown.core.models import Violation
from topdown.core.report import baseline
from topdown.core.rules.registration_lines import registration_lines

from ._oracle import NO_TIER_TAGS_TOML, check_source, parse

SIZE = ("fn-lines", "fn-target")
MSG = baseline.IDENT_SEPARATOR + "message:m"
BIG_TEST = "describe('a', () => {\n  it('x', () => {\n" + "    w();\n" * 160 + "  });\n});\n"


def _size(source: str, path: str, toml: str = "") -> list[Violation]:
    found = check_source(source, path, NO_TIER_TAGS_TOML + toml)
    return [entry for entry in found if entry.category in SIZE]


def _symbols(source: str, path: str = "src/a.test.ts", **kwargs: bool) -> list[str]:
    return [span.symbol for span in unit_spans(parse(source, path).blocks[0], **kwargs)]


def _owned(source: str) -> dict[str, set[int]]:
    owned, _ = registration_lines(parse(source, "src/a.test.ts").blocks[0])
    return {unit.symbol.removeprefix("[test] "): set(lines) for unit, lines in owned}


def _claimed(source: str) -> set[int]:
    return set(registration_lines(parse(source, "src/a.test.ts").blocks[0])[1])


class TestFileDecisionTests(unittest.TestCase):
    def test_test_globs_turns_a_plain_file_into_a_title_file(self) -> None:
        toml = '[paths]\ntest_globs = ["src/helper.ts"]\n'
        found = _size(BIG_TEST, "src/helper.ts", toml)
        self.assertEqual([entry.symbol for entry in found], ["[test] a / x"])

    def test_not_test_globs_keeps_old_symbols_in_a_test_named_file(self) -> None:
        toml = '[paths]\nnot_test_globs = ["src/a.test.ts"]\n'
        found = [e for e in _size(BIG_TEST, "src/a.test.ts", toml) if e.category == "fn-lines"]
        self.assertEqual(
            {(e.symbol, e.legacy_symbol) for e in found} - {("<module>#1", "")},
            {("<module>#1#1", "")} & {(e.symbol, e.legacy_symbol) for e in found},
        )
        self.assertTrue(found)
        self.assertFalse([e for e in found if "[test]" in e.symbol or e.legacy_symbol])

    def test_explicit_decision_overrides_the_path(self) -> None:
        self.assertEqual(_symbols(BIG_TEST, test_file=False), ["<module>#1", "<module>#1#1"])
        self.assertEqual(
            _symbols(BIG_TEST, "src/x.ts", test_file=True), ["[test] a", "[test] a / x"]
        )
        self.assertEqual(_symbols(BIG_TEST, "src/x.ts"), ["<module>#1", "<module>#1#1"])


class SymbolNamespaceTests(unittest.TestCase):
    def test_function_and_test_title_never_share_a_symbol(self) -> None:
        source = "function foo() { a(); }\nit('foo', () => { b(); });\nit('foo', () => { c(); });\n"
        symbols = _symbols(source)
        self.assertEqual(symbols, ["foo", "[test] foo", "[test] foo~2"])

    def test_a_function_named_like_a_title_does_not_rename_the_test(self) -> None:
        tests = "it('foo', () => { b(); });\n"
        with_function = _symbols("function foo() { a(); }\n" + tests)
        self.assertEqual(_symbols(tests), ["[test] foo"])
        self.assertIn("[test] foo", with_function)

    def test_untitled_registration_does_not_collide_with_anonymous_closures(self) -> None:
        source = (
            "it(a, () => { w(); });\nit(b, () => { w(); });\nrun(() => { z(); });\n"
            "it(c, () => { w(); });\n"
        )
        symbols = _symbols(source)
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertIn("<module>#3", symbols)  # a non-test closure keeps the old numbering
        self.assertIn("[test] <module>#2", symbols)


class ModuleIdentityTests(unittest.TestCase):
    def test_module_size_finding_stays_module_when_first_statement_is_describe(self) -> None:
        source = "describe('a', () => {\n  it('x', () => { y(); });\n});\n" + "top();\n" * 400
        found = [e for e in _size(source, "src/a.test.ts") if "<module>" in e.message]
        self.assertEqual([(e.symbol, e.legacy_symbol) for e in found], [("<module>", "<module>#1")])

    def test_v2_entry_written_by_old_code_still_matches(self) -> None:
        old = Violation("a.test.ts", 1, "CANON-01", "'<module>' is 400 body lines", "fn-lines")
        old = baseline_violation(old, "<module>#1")
        counts = baseline.count_violations([old])
        new = Violation(
            "a.test.ts", 1, "CANON-01", "'<module>' is 400 body lines", "fn-lines",
            symbol="<module>", legacy_symbol="<module>#1",
        )  # fmt: skip
        self.assertEqual(baseline.filter_with_baseline([new], _as_v2(counts)).remaining, [])

    def test_non_test_findings_never_carry_a_legacy_symbol(self) -> None:
        source = "function big() {\n" + "  w();\n" * 120 + "}\n"
        found = _size(source, "src/a.ts")
        self.assertEqual([(e.symbol, e.legacy_symbol) for e in found], [("big", "")])
        module = "const k = {\n" + "  a: w(),\n" * 400 + "};\nwork();\n"
        for entry in _size(module, "src/a.test.ts"):
            self.assertEqual(entry.legacy_symbol, "")


def baseline_violation(entry: Violation, symbol: str) -> Violation:
    from dataclasses import replace

    return replace(entry, symbol=symbol)


def _as_v2(counts: baseline.BaselineCounts) -> baseline.BaselineCounts:
    return {
        (key[0], key[1], key[2], baseline.LEGACY_V2_MARK + key[3]): count
        for key, count in counts.items()
    }


class OwnLinesTests(unittest.TestCase):
    def test_160_tiny_tests_in_a_describe_give_no_finding(self) -> None:
        tests = "".join(f"  it('t{i}', () => {{\n    x();\n  }});\n" for i in range(160))
        source = "describe('a', () => {\n" + tests + "});\n"
        self.assertEqual(_size(source, "src/a.test.ts"), [])
        self.assertEqual(_owned(source)["a"], {482})  # only its own closing line

    def test_nested_registration_lines_are_excluded_at_any_depth(self) -> None:
        source = (
            "describe('a', () => {\n  describe('b', () => {\n    it('x', () => {\n"
            "      y();\n    });\n  });\n  own();\n});\n"
        )
        self.assertEqual(_owned(source), {"a": {7, 8}, "a / b": {6}, "a / b / x": {4, 5}})
        self.assertEqual(_claimed(source), {1, 2, 3, 4, 5, 6, 7, 8})

    def test_a_shared_closing_line_stays_counted_in_the_parent(self) -> None:
        source = "describe('d', () => {\n  it('a', () => {\n    x();\n  }); helper();\n});\n"
        self.assertEqual(_owned(source)["d"], {4, 5})

    def test_a_loop_keeps_its_own_header_lines(self) -> None:
        source = "for (const c of cs) {\n  it('a', () => {\n    x();\n  });\n}\n"
        self.assertEqual(_claimed(source), {2, 3, 4})

    def test_two_registrations_on_one_line_are_both_excluded(self) -> None:
        source = "describe('d', () => {\n  it('a', () => {}); it('b', () => {}); // end\n});\n"
        self.assertEqual(_owned(source)["d"], {3})

    def test_a_big_argument_table_stays_counted_in_the_describe(self) -> None:
        rows = "".join(f"    [{i}, {i}],\n" for i in range(200))
        source = (
            "describe('d', () => {\n  it.each([\n"
            + rows
            + "  ])('x', () => {\n    y();\n  });\n});\n"
        )
        owned = _owned(source)
        self.assertGreaterEqual(len(owned["d"]), 200)
        found = [e for e in _size(source, "src/a.test.ts") if e.category == "fn-lines"]
        self.assertEqual([e.symbol for e in found], ["[test] d"])

    def test_non_test_file_gets_no_registration_exclusion(self) -> None:
        source = "describe('a', () => {\n" + "  w();\n" * 400 + "});\n"
        modules = [e for e in _size(source, "src/a.ts") if "<module>" in e.message]
        self.assertEqual(len(modules), 1)
        self.assertNotIn("[test]", " ".join(e.symbol for e in _size(source, "src/a.ts")))


BODY = "  w();\n" * 160


class ModifierTests(unittest.TestCase):
    def test_each_confirmed_form_is_a_registration(self) -> None:
        forms = (
            "describe.runIf(x)('s', () => {\n" + BODY + "});\n",
            "describe.skipIf(x)('s', () => {\n" + BODY + "});\n",
            "test.skipIf(x)('s', () => {\n" + BODY + "});\n",
            "test.runIf(x)('s', () => {\n" + BODY + "});\n",
            "test.for(table)('s', () => {\n" + BODY + "});\n",
            "test.if(x)('s', () => {\n" + BODY + "});\n",
            "test.todoIf(x)('s', () => {\n" + BODY + "});\n",
            "describe.skipIf(x).each(t)('s', () => {\n" + BODY + "});\n",
            "test.concurrent.for(t)('s', () => {\n" + BODY + "});\n",
        )
        for source in forms:
            with self.subTest(source.split("\n")[0]):
                found = [e for e in _size(source, "src/a.test.ts") if e.category == "fn-lines"]
                self.assertEqual([e.symbol for e in found], ["[test] s"])

    def test_unknown_modifier_stays_summed(self) -> None:
        source = "it.fails('s', () => {\n" + BODY + "});\n"
        found = _size(source, "src/a.test.ts")
        self.assertTrue(found)
        self.assertFalse([e for e in found if "[test]" in e.symbol])

    def test_a_user_object_with_an_if_method_is_not_a_registration(self) -> None:
        for callee in ("foo.if(x)", "foo.runIf(x)", "foo.it.if(x)", "it('a')"):
            source = f"{callee}('s', () => {{\n" + BODY + "});\n"
            found = _size(source, "src/a.test.ts")
            with self.subTest(callee):
                self.assertTrue(found)
                self.assertFalse([e for e in found if "[test]" in e.symbol])

    def test_a_big_table_in_the_condition_stays_counted(self) -> None:
        rows = "".join(f"  [{i}, {i}],\n" for i in range(200))
        source = "test.for([\n" + rows + "])('s', () => {\n  y();\n});\n"
        found = [e for e in _size(source, "src/a.test.ts") if "<module>" in e.message]
        self.assertEqual(len(found), 1)
        self.assertGreaterEqual(found[0].measure or 0, 200)


class StaleEntryTests(unittest.TestCase):
    def test_only_module_v2_entries_are_named(self) -> None:
        counts = {
            ("a.ts", "CANON-01", "fn-lines", "v2:symbol:foo" + MSG): 1,
            ("a.ts", "CANON-01", "fn-lines", "v2:symbol:<module>" + MSG): 1,
            ("a.ts", "CANON-01", "fn-lines", "symbol:<module>" + MSG): 1,
        }
        stale = baseline.stale_entries(counts, [])
        self.assertEqual([key[3] for key in stale], ["v2:symbol:<module>" + MSG])

    def test_a_partly_used_entry_still_counts(self) -> None:
        key = ("a.ts", "CANON-01", "fn-lines", "v2:symbol:<module>" + MSG)
        probe = Violation(
            "a.ts", 1, "CANON-01", "m", "fn-lines", symbol="<module>", legacy_symbol="<module>"
        )
        self.assertEqual(baseline.stale_entries({key: 1}, [probe]), [])  # fully used
        self.assertEqual(baseline.stale_entries({key: 2}, [probe]), [key])  # half used: one left
        self.assertEqual(baseline.stale_entries({key: 2}, []), [key])


class StaleNoteTests(unittest.TestCase):
    def test_plain_baseline_check_prints_one_note_and_keeps_the_result(self) -> None:
        import contextlib
        import io

        from topdown.shell.check_baseline import unsuppressed_positions

        key = ("a.ts", "CANON-01", "fn-lines", "v2:symbol:<module>" + MSG)
        other = ("a.ts", "CANON-01", "fn-lines", "v2:symbol:foo" + MSG)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = unsuppressed_positions([], {key: 3, other: 1})
        self.assertEqual(result, ([], 0))
        self.assertEqual(err.getvalue().count("1 version-2 <module>"), 1)
        quiet = io.StringIO()
        with contextlib.redirect_stderr(quiet):
            unsuppressed_positions([], {other: 1})
        self.assertEqual(quiet.getvalue(), "")


class FingerprintTests(unittest.TestCase):
    def test_fingerprints_name_units_under_both_test_file_decisions(self) -> None:
        from topdown.core.report.diff_findings import unit_fingerprints

        prints = unit_fingerprints(parse(BIG_TEST, "src/a.test.ts"))
        self.assertTrue({"<module>#1#1", "[test] a / x"} <= set(prints))


if __name__ == "__main__":
    unittest.main()
