"""Pins for the pure HEAD-diff layer: symbol and fingerprint identity, touched hunks (spec 11.1)."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from typing import Literal

from tests.unit._oracle import parse
from topdown.core.ir.unit_symbols import UnitSpan
from topdown.core.models import Violation
from topdown.core.report import diff_findings
from topdown.core.report.diff_findings import INHERITED_SUFFIX

FRAGMENT_TEXT = "'_g' is 3 lines with one caller ('f') -> inline it."


def finding(
    rule: str,
    symbol: str,
    *,
    category: str | None = "fn-lines",
    line: int = 1,
    message: str = "Function is too long.",
    level: Literal["block", "warn"] = "block",
) -> Violation:
    return Violation("pkg/a.py", line, rule, message, category, level=level, symbol=symbol)


def fragment(
    symbol: str,
    *,
    category: str = "single-use-tiny",
    level: Literal["block", "warn"] = "warn",
) -> Violation:
    return Violation("pkg/a.py", 9, "LLM-01", FRAGMENT_TEXT, category, level=level, symbol=symbol)


def inherit(
    new: list[Violation],
    head: list[Violation],
    *,
    callers: dict[str, frozenset[str]],
    head_symbols: frozenset[str],
) -> tuple[Violation, ...]:
    return diff_findings.inherit_split_levels(new, head, callers=callers, head_symbols=head_symbols)


class PreExistingTests(unittest.TestCase):
    def test_same_symbol_preexisting(self) -> None:
        head = [finding("CANON-01", "run")]
        current = [finding("CANON-01", "run", line=7)]
        self.assertEqual(
            diff_findings.new_findings(current, head, current_prints={}, head_prints={}), ()
        )

    def test_message_change_still_preexisting(self) -> None:
        head = [finding("CANON-01", "run", message="Function has 17 lines.")]
        current = [finding("CANON-01", "run", message="Function has 18 lines.")]
        self.assertEqual(
            diff_findings.new_findings(current, head, current_prints={}, head_prints={}), ()
        )

    def test_rename_preexisting_by_fingerprint(self) -> None:
        head = [finding("CANON-01", "old")]
        current = [finding("CANON-01", "new")]
        self.assertEqual(
            diff_findings.new_findings(
                current,
                head,
                current_prints={"new": "body-fp"},
                head_prints={"old": "body-fp"},
            ),
            (),
        )

    def test_split_creates_new(self) -> None:
        head = [finding("CANON-01", "f")]
        current = [finding("CANON-01", "f_a"), finding("CANON-01", "f_b")]
        self.assertEqual(
            diff_findings.new_findings(
                current,
                head,
                current_prints={"f_a": "fp-a", "f_b": "fp-b"},
                head_prints={"f": "fp-f"},
            ),
            tuple(current),
        )

    def test_multiset(self) -> None:
        head = [finding("LLM-03", "run")]
        current = [finding("LLM-03", "run", line=3), finding("LLM-03", "run", line=9)]
        result = diff_findings.new_findings(current, head, current_prints={}, head_prints={})
        self.assertEqual(result, (current[1],))

    def test_rule_and_category_must_match(self) -> None:
        head = [finding("CANON-01", "run", category="fn-lines")]
        current = [finding("CANON-01", "run", category="fn-target")]
        self.assertEqual(
            diff_findings.new_findings(current, head, current_prints={}, head_prints={}),
            tuple(current),
        )

    def test_symbol_match_claims_before_fingerprint(self) -> None:
        head = [finding("CANON-01", "a")]
        current = [finding("CANON-01", "b", line=2), finding("CANON-01", "a", line=5)]
        result = diff_findings.new_findings(
            current,
            head,
            current_prints={"a": "changed", "b": "fp-old"},
            head_prints={"a": "fp-old"},
        )
        self.assertEqual(result, (current[0],))

    def test_unattached_findings_never_match_by_empty_symbol(self) -> None:
        head = [finding("CANON-01", "")]
        current = [finding("CANON-01", "")]
        self.assertEqual(
            diff_findings.new_findings(current, head, current_prints={}, head_prints={}),
            tuple(current),
        )


class TouchedTests(unittest.TestCase):
    def test_touched_only_intersecting(self) -> None:
        spans = (UnitSpan("f", 1, 5), UnitSpan("g", 7, 12))
        current = [finding("CANON-01", "f", line=3), finding("CANON-01", "g", line=9)]
        self.assertEqual(diff_findings.touched_findings(current, spans, ((3, 3),)), (current[0],))

    def test_hunk_bounds_are_inclusive(self) -> None:
        spans = (UnitSpan("f", 1, 5),)
        current = [finding("CANON-01", "f", line=2)]
        self.assertEqual(diff_findings.touched_findings(current, spans, ((5, 9),)), tuple(current))
        self.assertEqual(diff_findings.touched_findings(current, spans, ((6, 9),)), ())

    def test_module_findings_touched_when_any_hunk_exists(self) -> None:
        current = [finding("CANON-01", "<module>", line=1)]
        self.assertEqual(diff_findings.touched_findings(current, (), ((50, 52),)), tuple(current))
        self.assertEqual(diff_findings.touched_findings(current, (), ()), ())

    def test_no_hunks_touches_nothing(self) -> None:
        spans = (UnitSpan("f", 1, 5),)
        current = [finding("CANON-01", "f", line=2)]
        self.assertEqual(diff_findings.touched_findings(current, spans, ()), ())


class FingerprintTests(unittest.TestCase):
    def _prints(self, source: str, path: str = "pkg/a.py") -> dict[str, str]:
        return diff_findings.unit_fingerprints(parse(source, path))

    def test_rust_mod_function_rename_keeps_fingerprint(self) -> None:
        body = "(v: i32) -> i32 { if v > 0 { return v; } 0 }\n"
        old = self._prints("pub mod inner {\n    fn run" + body + "}\n", "a.rs")
        new = self._prints("pub mod inner {\n    fn run_fast" + body + "}\n", "a.rs")
        self.assertEqual(old["inner::run"], new["inner::run_fast"])

    def test_rust_trait_impl_method_rename_keeps_fingerprint(self) -> None:
        shell = "trait Tr { fn run(&self) -> i32; }\nstruct S;\nimpl Tr for S {\n"
        body = "(&self) -> i32 { if true { return 1; } 0 }\n}\n"
        old = self._prints(shell + "    fn run" + body, "a.rs")
        new = self._prints(shell + "    fn run_fast" + body, "a.rs")
        method_old = [key for key in old if key.endswith("run")]
        method_new = [key for key in new if key.endswith("run_fast")]
        self.assertEqual(len(method_old), 1, old)
        self.assertEqual(old[method_old[0]], new[method_new[0]])

    def test_leaf_name_splits_on_double_colon(self) -> None:
        self.assertEqual(diff_findings.leaf_name("S as Tr::deep"), "deep")
        self.assertEqual(diff_findings.leaf_name("inner::deep"), "deep")

    def test_rename_keeps_fingerprint(self) -> None:
        old = self._prints("def old(x):\n    return x + 1\n")
        new = self._prints("def new(x):\n    return x + 1\n")
        self.assertEqual(old["old"], new["new"])

    def test_comments_and_whitespace_ignored(self) -> None:
        plain = self._prints("def f(x):\n    return x + 1\n")
        noisy = self._prints("def f(x):\n    # note\n    return   x+1\n")
        self.assertEqual(plain["f"], noisy["f"])

    def test_body_change_changes_fingerprint(self) -> None:
        before = self._prints("def f(x):\n    return x + 1\n")
        after = self._prints("def f(x):\n    return x + 2\n")
        self.assertNotEqual(before["f"], after["f"])

    def test_stable_across_calls_and_per_symbol(self) -> None:
        source = "def a(x):\n    return x\n\n\ndef b(x):\n    return -x\n"
        first = self._prints(source)
        self.assertEqual(first, self._prints(source))
        self.assertEqual(set(first), {"a", "b"})
        self.assertNotEqual(first["a"], first["b"])


SUFFIX = " (split off {callers} to resolve {key}; the cut must pay for itself)"


class SplitInheritanceTests(unittest.TestCase):
    def test_split_of_fn_lines_blocks(self) -> None:
        head = [finding("CANON-01", "f", category="fn-lines")]
        result = inherit(
            [fragment("_g")],
            head,
            callers={"_g": frozenset({"f"})},
            head_symbols=frozenset({"f"}),
        )
        self.assertEqual(result[0].level, "block")
        expected = FRAGMENT_TEXT + SUFFIX.format(callers="'f'", key="CANON-01/fn-lines")
        self.assertEqual(result[0].message, expected)

    def test_preexisting_helper_unchanged(self) -> None:
        head = [finding("CANON-01", "f", category="fn-lines")]
        new = [fragment("_g")]
        result = inherit(
            new,
            head,
            callers={"_g": frozenset({"f"})},
            head_symbols=frozenset({"f", "_g"}),
        )
        self.assertEqual(result, tuple(new))

    def test_plain_check_stays_warn(self) -> None:
        # Plain check has no HEAD to compare against, so no split source is ever found.
        new = [fragment("_g")]
        result = inherit(new, [], callers={"_g": frozenset({"f"})}, head_symbols=frozenset({"f"}))
        self.assertEqual(result, tuple(new))

    def test_highest_level_among_callers_wins(self) -> None:
        head = [
            finding("CANON-01", "f", category="fn-lines", level="warn"),
            finding("CANON-05", "g", category="complexity", level="block"),
        ]
        result = inherit(
            [fragment("_g")],
            head,
            callers={"_g": frozenset({"f", "g"})},
            head_symbols=frozenset({"f", "g"}),
        )
        self.assertEqual(result[0].level, "block")
        expected = FRAGMENT_TEXT + SUFFIX.format(callers="'f', 'g'", key="CANON-05/complexity")
        self.assertEqual(result[0].message, expected)

    def test_caller_without_split_finding_keeps_warn(self) -> None:
        head = [finding("CANON-01", "f", category="fn-lines")]
        new = [fragment("_g")]
        result = inherit(
            new,
            head,
            callers={"_g": frozenset({"f", "h"})},
            head_symbols=frozenset({"f", "h"}),
        )
        self.assertEqual(result, tuple(new))

    def test_never_lowers_an_own_block_level(self) -> None:
        head = [finding("CANON-01", "f", category="fn-lines", level="warn")]
        result = inherit(
            [fragment("_g", level="block")],
            head,
            callers={"_g": frozenset({"f"})},
            head_symbols=frozenset({"f"}),
        )
        self.assertEqual(result[0].level, "block")
        self.assertTrue(
            result[0].message.endswith(
                INHERITED_SUFFIX.format(callers="'f'", key="CANON-01/fn-lines")
            )
        )

    def test_no_callers_keeps_warn(self) -> None:
        head = [finding("CANON-01", "f", category="fn-lines")]
        new = [fragment("_g")]
        result = inherit(new, head, callers={}, head_symbols=frozenset({"f"}))
        self.assertEqual(result, tuple(new))

    def test_non_fragment_findings_untouched(self) -> None:
        head = [finding("CANON-01", "f", category="fn-lines")]
        new = [finding("CANON-01", "_g", category="fn-lines")]
        result = inherit(
            new,
            head,
            callers={"_g": frozenset({"f"})},
            head_symbols=frozenset({"f"}),
        )
        self.assertEqual(result, tuple(new))


class CallerMapTests(unittest.TestCase):
    def test_callers_by_symbol_maps_local_calls(self) -> None:
        source = "def f(x):\n    return _g(x)\n\n\ndef _g(x):\n    return x + 1\n"
        callers = diff_findings.callers_by_symbol(parse(source, "pkg/a.py"))
        self.assertEqual(callers, {"_g": frozenset({"f"})})

    def test_callers_by_symbol_sees_method_callers(self) -> None:
        source = (
            "class C:\n"
            "    def run(self, v):\n"
            "        return self._g(v)\n\n"
            "    def _g(self, v):\n"
            "        spare = v + 1\n"
            "        spare += 2\n"
            "        return spare\n"
        )
        callers = diff_findings.callers_by_symbol(parse(source, "pkg/a.py"))
        self.assertEqual(callers, {"C._g": frozenset({"C.run"})})


class PurityTests(unittest.TestCase):
    def test_module_has_no_filesystem_or_os_access(self) -> None:
        source = Path(diff_findings.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        self.assertFalse(imported & {"os", "io", "shutil", "tempfile", "json", "subprocess"})
        self.assertNotIn("open(", source)
        self.assertNotIn(".read_text(", source)


if __name__ == "__main__":
    unittest.main()
