"""Rust directive-parse shape checks that conformance cannot express.

Engine-level Rust cases (findings per snippet, CLI exit codes and text output) live in
tests/conformance/cases/rust.json (the rs-w9-* cases). What remains here inspects the parse tree
(`block.directives[...]`) and the Violation API, which the JSON/CLI contract does not expose.
"""

from __future__ import annotations

import unittest

from topdown.core.models import Violation, format_rule_label

from ._oracle import parse


class TestRustParseShape(unittest.TestCase):
    def test_violation_api_and_directive_parse_shape(self) -> None:
        default_v = Violation("lib.rs", 1, "CANON-01", "msg")
        self.assertEqual((default_v.category, default_v.confidence), (None, "structural"))
        self.assertEqual(format_rule_label(default_v.rule, default_v.category), "[CANON-01]")
        self.assertEqual(format_rule_label("LLM-02", "panic-unwrap"), "[LLM-02/panic-unwrap]")

        (block,) = parse(
            '// topdown-ignore(LLM-02/default-fallback, reason="x for tests")\n'
            '// topdown-ignore(CANON-03/bogus, reason="unknown category for tests")\n'
            "pub fn noop() {}\n",
            "lib.rs",
        ).blocks
        self.assertEqual(block.directives[1].rules, frozenset({"LLM-02/default-fallback"}))
        self.assertFalse(block.directives[1].is_wildcard)
        self.assertEqual(block.directives[2].rules, frozenset({"CANON-03/bogus"}))
        self.assertFalse(block.directives[2].is_wildcard)

    def test_malformed_category_tokens_parse_to_no_rules(self) -> None:
        malformed_tokens = (
            "CANON-03/tuple_width",
            "CANON-03/TupleWidth",
            "CANON-03/arity/extra",
            "CANON-03/",
            "CANON-03-foo",
        )
        for token in malformed_tokens:
            src = (
                f'// topdown-ignore({token}, reason="malformed category for tests")\n'
                "pub struct BadState {\n"
                "    pub is_loading: bool,\n"
                "    pub is_error: bool,\n"
                "}\n"
            )
            (block,) = parse(src, "malformed.rs").blocks
            self.assertEqual(block.directives[1].rules, frozenset(), msg=token)
            self.assertFalse(block.directives[1].is_wildcard, msg=token)

        valid_src = (
            "// topdown-ignore(CANON-03, CANON-03/state-candidate, "
            'reason="valid comma for tests")\n'
            "pub struct First {\n    pub is_loading: bool,\n    pub is_error: bool,\n}\n"
            '// topdown-ignore(reason="valid space and paren", '
            "(CANON-03 CANON-03/state-candidate))\n"
            "pub struct Second {\n    pub is_loading: bool,\n    pub is_error: bool,\n}\n"
        )
        (valid_block,) = parse(valid_src, "valid.rs").blocks
        for directive_line in (1, 6):
            valid_directive = valid_block.directives[directive_line]
            self.assertEqual(
                valid_directive.rules, frozenset({"CANON-03", "CANON-03/state-candidate"})
            )
            self.assertFalse(valid_directive.is_wildcard)


if __name__ == "__main__":
    unittest.main()
