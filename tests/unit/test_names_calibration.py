"""LLM-03 single-char flags every one-letter binding; vague-name exemptions stay (Task 0.15b)."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import NO_TIER_TAGS_TOML, check_source

PY_LOOP_INDEX = "def run(count):\n    for i in range(count):\n        print(i)\n"
PY_X_PARAM = "def square(x: int) -> int:\n    return x * x\n"
PY_TWO_PARAM_DEF = "def cmp(a, b):\n    return a - b\n"
PY_UNDERSCORE = "def run(items):\n    for _ in items:\n        pass\n"
TS_COMPARATOR = (
    "export function sorted(xs: number[]): number[] {\n    return xs.sort((a, b) => a - b);\n}\n"
)
TS_HANDLER = 'const matched = entries.filter((e) => e.value === "search");\n'
RUST_UPPER_LET = "fn f() {\n    let C = 3;\n    let _ = C;\n}\n"
RUST_FMT = "impl X {\n    fn fmt(&self, f: &mut Formatter) -> Result {\n        Ok(())\n    }\n}\n"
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


class SingleCharFlaggedTests(unittest.TestCase):
    def test_loop_index_i_flagged_warn(self) -> None:
        found = single_char_of(PY_LOOP_INDEX, "loop.py")
        self.assertEqual(len(found), 1)
        self.assertIn("'i'", found[0].message)
        self.assertEqual([entry.level for entry in found], ["warn"])

    def test_param_x_flagged(self) -> None:
        self.assertEqual(len(single_char_of(PY_X_PARAM, "sq.py")), 1)

    def test_comparator_a_b_flagged(self) -> None:
        self.assertEqual(len(single_char_of(TS_COMPARATOR, "sort.ts")), 2)

    def test_two_param_def_a_b_flagged(self) -> None:
        self.assertEqual(len(single_char_of(PY_TWO_PARAM_DEF, "cmp.py")), 2)

    def test_closure_e_flagged(self) -> None:
        self.assertEqual(len(single_char_of(TS_HANDLER, "entries.ts")), 1)

    def test_rust_f_flagged(self) -> None:
        self.assertEqual(len(single_char_of(RUST_FMT, "fmt.rs")), 1)

    def test_upper_let_flagged(self) -> None:
        self.assertEqual(len(single_char_of(RUST_UPPER_LET, "f.rs")), 1)

    def test_swift_for_tuple_flagged(self) -> None:
        self.assertEqual(len(single_char_of(SWIFT_FOR_TUPLE, "Table.swift")), 2)


class SingleCharExemptTests(unittest.TestCase):
    def test_underscore_not_flagged(self) -> None:
        self.assertEqual(single_char_of(PY_UNDERSCORE, "loop_us.py"), [])


class VagueNameExemptionTests(unittest.TestCase):
    def test_vague_same_as_type(self) -> None:
        self.assertEqual(vague_of(SWIFT_DATA_PARAM, "Sender.swift"), [])

    def test_vague_other_type_flagged(self) -> None:
        self.assertEqual(len(vague_of(SWIFT_OTHER_TYPE, "Sender.swift")), 1)


if __name__ == "__main__":
    unittest.main()
