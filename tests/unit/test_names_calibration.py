"""LLM-03 single-char idioms and vague-name exemptions (Task 0.15, spec §7.0.5.2)."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import NO_TIER_TAGS_TOML, check_source

PY_LOOP_INDEX = "def run():\n    for i in range(3):\n        print(i)\n"
PY_TWO_PARAM_DEF = "def cmp(a, b):\n    return a - b\n"
TS_COMPARATOR = (
    "export function sorted(xs: number[]): number[] {\n    return xs.sort((a, b) => a - b);\n}\n"
)
TS_SHORT_CLOSURE = (
    "export function ids(items: Item[]): number[] {\n    return items.map(q => q.id);\n}\n"
)
TS_LONG_CLOSURE = (
    "export function ids(items: Item[]): number[] {\n"
    "    return items.map(q => {\n"
    "        const x = q.id;\n"
    "        const y = x + 1;\n"
    "        return y;\n"
    "    });\n"
    "}\n"
)
RUST_UPPER_LET = "fn f() {\n    let C = 3;\n    let _ = C;\n}\n"
RUST_FMT = "impl X {\n    fn fmt(&self, f: &mut Formatter) -> Result {\n        Ok(())\n    }\n}\n"
RUST_LOOP_BODY = (
    "fn f(xs: Vec<u8>) {\n    for q in xs {\n        let i = q;\n        let _ = i;\n    }\n}\n"
)
SWIFT_DATA_PARAM = "class Sender {\n    func send(data: Data) {}\n}\n"
SWIFT_OTHER_TYPE = "class Sender {\n    func send(data: Payload) {}\n}\n"
SWIFT_FOR_TUPLE = (
    "class Table {\n"
    "    func total(rows: [String: Int]) -> Int {\n"
    "        var sum = 0\n"
    "        for (k, v) in rows {\n"
    "            sum += v\n"
    "        }\n"
    "        return sum\n"
    "    }\n"
    "}\n"
)


# [L0] Single-Char Findings (LLM-03/single-char) For One Source, Under No Tier-Tag Requirement
def single_char_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [entry for entry in found if (entry.rule, entry.category) == ("LLM-03", "single-char")]


# [L0] Vague-Name Findings (LLM-03/vague-name) For One Source, Under No Tier-Tag Requirement
def vague_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [entry for entry in found if (entry.rule, entry.category) == ("LLM-03", "vague-name")]


class SingleCharIdiomTests(unittest.TestCase):
    def test_loop_index_ok(self) -> None:
        self.assertEqual(single_char_of(PY_LOOP_INDEX, "loop.py"), [])

    def test_comparator_ab_ok(self) -> None:
        self.assertEqual(single_char_of(TS_COMPARATOR, "sort.ts"), [])

    def test_short_closure_param_ok(self) -> None:
        self.assertEqual(single_char_of(TS_SHORT_CLOSURE, "ids.ts"), [])

    def test_upper_let_flagged(self) -> None:
        self.assertEqual(len(single_char_of(RUST_UPPER_LET, "f.rs")), 1)

    def test_rust_f_ok(self) -> None:
        self.assertEqual(single_char_of(RUST_FMT, "fmt.rs"), [])

    def test_swift_for_tuple_ok(self) -> None:
        self.assertEqual(single_char_of(SWIFT_FOR_TUPLE, "Table.swift"), [])

    def test_two_param_def_is_not_a_comparator(self) -> None:
        self.assertEqual(len(single_char_of(PY_TWO_PARAM_DEF, "cmp.py")), 2)

    def test_long_closure_param_flagged(self) -> None:
        self.assertEqual(len(single_char_of(TS_LONG_CLOSURE, "ids.ts")), 1)

    def test_loop_body_binding_is_not_a_loop_index(self) -> None:
        self.assertEqual(len(single_char_of(RUST_LOOP_BODY, "f.rs")), 2)


class VagueNameExemptionTests(unittest.TestCase):
    def test_vague_same_as_type(self) -> None:
        self.assertEqual(vague_of(SWIFT_DATA_PARAM, "Sender.swift"), [])

    def test_vague_other_type_flagged(self) -> None:
        self.assertEqual(len(vague_of(SWIFT_OTHER_TYPE, "Sender.swift")), 1)


if __name__ == "__main__":
    unittest.main()
