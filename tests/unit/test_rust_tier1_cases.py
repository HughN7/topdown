"""Rust directive-parse shape checks that conformance cannot express.

Engine-level Rust cases (findings per snippet, CLI exit codes and text output) live in
tests/conformance/cases/rust.json (the rs-w9-* cases). What remains here inspects the parse tree
(`block.directives[...]`) and the Violation API, which the JSON/CLI contract does not expose.
Conformance steps check violations by presence, so the exact counts and clean negatives that the
JSON cannot assert also live here, under the same rule config the conformance cases use.
"""

from __future__ import annotations

import unittest
from functools import partial

from topdown.core.models import Violation, format_rule_label

from ._oracle import check_source, parse

RUST_TOML = (
    "[thresholds]\nrequire_tier_tags = false\n"
    "[rules]\n"
    '"LLM-03" = false\n"LLM-06" = false\n"LLM-08" = false\n"CANON-03/arity" = false\n'
)
check_rust_source = partial(check_source, toml_text=RUST_TOML)


def _canon01_at_line_one(source: str, filename: str) -> list[Violation]:
    return [
        finding
        for finding in check_rust_source(source, filename)
        if finding.rule == "CANON-01" and finding.line == 1
    ]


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

    def test_depth2_else_has_no_finding_besides_guard_clause(self) -> None:
        depth2_else = (
            "pub fn flat(a: bool, b: bool) -> i64 {\n"
            "    if a {\n"
            "        if b {\n"
            "            return 1;\n"
            "        } else {\n"
            "            return 2;\n"
            "        }\n"
            "    }\n"
            "    0\n"
            "}\n"
        )
        # guard-clause flags the else after `return 1` by design; the depth-2 if/else must add
        # no other finding.
        non_guard = [
            finding
            for finding in check_rust_source(depth2_else, "ok.rs")
            if finding.category != "guard-clause"
        ]
        self.assertEqual(non_guard, [])

    def test_file_size_exact_findings_and_packed_count(self) -> None:
        monolith = "\n".join(
            f"pub fn fn_{idx}(value: i32) -> i32 {{\n"
            + "".join(f"    let step_{step} = value + {step};\n" for step in range(28))
            + "    value\n}\n"
            for idx in range(40)
        )
        self.assertEqual(len(_canon01_at_line_one(monolith, "src/big.rs")), 1)
        self.assertEqual(_canon01_at_line_one(monolith, "test/big.rs"), [])
        waived = '// topdown-ignore(CANON-01, reason="standalone CLI for tests")\n' + monolith
        self.assertEqual(_canon01_at_line_one(waived, "src/big.rs"), [])

        packed = (
            "pub fn make_buf() -> [u8; 32] {\n"
            "    let buf = [0u8; 32];\n"
            "    let vec_buf = vec![0; 16];\n"
            "    let first = 1; let second = 2;\n"
            "    buf\n"
            "}\n"
        )
        llm05 = [
            finding
            for finding in check_rust_source(packed, "src/packed.rs")
            if finding.rule == "LLM-05"
        ]
        self.assertEqual(len(llm05), 1, msg=str(llm05))


if __name__ == "__main__":
    unittest.main()
