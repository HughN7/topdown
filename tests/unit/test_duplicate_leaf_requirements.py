"""LLM-08/duplicate-leaf and Swift protocol requirements (Wave 9 lane 3c).

A method that implements a protocol requirement has its shape imposed by the protocol, so an
identical body on another conforming type is not real duplication. Only a conformance visible in
the same file exempts it; private helpers and methods that no protocol requires still count.
"""

from __future__ import annotations

import unittest

from ._oracle import check_source

FIELDS = "    var first: Int\n    var second: Int\n"
ENCODE = (
    "    func encode(to encoder: Encoder) throws {\n"
    "        var container = encoder.container(keyedBy: Keys.self)\n"
    "        try container.encode(first, forKey: .first)\n"
    "        try container.encode(second, forKey: .second)\n"
    "        let total = first + second\n"
    "        let doubled = total * 2\n"
    "        print(doubled)\n"
    "    }\n"
)
HELPER_BODY = (
    "(value: Int) -> Int {\n"
    "        var total = value * 2\n"
    "        total += value\n"
    "        total -= 1\n"
    "        let doubled = total * 3\n"
    "        print(doubled)\n"
    "        return doubled\n"
    "    }\n"
)
HELPER = "    private func helper" + HELPER_BODY
PLAIN_METHOD = "    func describe" + HELPER_BODY
COMPARE = (
    "    static func < (lhs: Self, rhs: Self) -> Bool {\n"
    "        let left = lhs.major * 1000 + lhs.minor\n"
    "        let right = rhs.major * 1000 + rhs.minor\n"
    "        let gap = right - left\n"
    "        let scaled = gap * 2\n"
    "        print(scaled)\n"
    "        return gap > 0\n"
    "    }\n"
)
VERSION_FIELDS = "    var major: Int\n    var minor: Int\n"


# [L0] (Line, Category) Of LLM-08 Findings
def dup_lines(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path)
    return [(v.line, v.category) for v in found if v.rule == "LLM-08"]


class SwiftRequirementExemptionTests(unittest.TestCase):
    def test_encodable_requirement_is_not_a_duplicate(self) -> None:
        source = (
            f"struct A: Encodable {{\n{FIELDS}{ENCODE}}}\n\n"
            f"struct B: Encodable {{\n{FIELDS}{ENCODE}}}\n"
        )
        self.assertEqual(dup_lines(source, "Pair.swift"), [])

    def test_codable_table_entry_exempts_encode_to(self) -> None:
        source = (
            f"struct A: Codable {{\n{FIELDS}{ENCODE}}}\n\n"
            f"struct B: Codable {{\n{FIELDS}{ENCODE}}}\n"
        )
        self.assertEqual(dup_lines(source, "Codable.swift"), [])

    def test_comparable_table_entry_exempts_operator(self) -> None:
        source = (
            f"struct A: Comparable {{\n{VERSION_FIELDS}{COMPARE}}}\n\n"
            f"struct B: Comparable {{\n{VERSION_FIELDS}{COMPARE}}}\n"
        )
        self.assertEqual(dup_lines(source, "Comparable.swift"), [])

    def test_conformance_declared_on_an_extension_counts(self) -> None:
        source = (
            f"struct A {{\n{FIELDS}}}\n\n"
            f"extension A: Encodable {{\n{ENCODE}}}\n\n"
            f"struct B: Encodable {{\n{FIELDS}{ENCODE}}}\n"
        )
        self.assertEqual(dup_lines(source, "Extension.swift"), [])


class SwiftStillFlaggedTests(unittest.TestCase):
    def test_identical_private_helpers_are_still_flagged(self) -> None:
        source = (
            f"struct A: Encodable {{\n{FIELDS}{HELPER}}}\n\n"
            f"struct B: Encodable {{\n{FIELDS}{HELPER.replace('helper', 'other')}}}\n"
        )
        self.assertEqual(dup_lines(source, "Helpers.swift"), [(17, "duplicate-leaf")])

    def test_encode_on_types_without_conformance_is_still_flagged(self) -> None:
        source = f"struct A {{\n{FIELDS}{ENCODE}}}\n\nstruct B {{\n{FIELDS}{ENCODE}}}\n"
        self.assertEqual(dup_lines(source, "Plain.swift"), [(17, "duplicate-leaf")])

    def test_unrequired_method_on_conforming_type_is_still_flagged(self) -> None:
        source = (
            f"struct A: Encodable {{\n{FIELDS}{PLAIN_METHOD}}}\n\n"
            f"struct B: Encodable {{\n{FIELDS}{PLAIN_METHOD}}}\n"
        )
        self.assertEqual(dup_lines(source, "Describe.swift"), [(17, "duplicate-leaf")])

    def test_override_duplicates_are_still_flagged(self) -> None:
        source = (
            f"class Base {{\n    func work{HELPER_BODY}}}\n\n"
            f"class Sub: Base {{\n    override func work{HELPER_BODY}}}\n\n"
            f"class Other: Base {{\n    override func work{HELPER_BODY}}}\n"
        )
        self.assertEqual(
            dup_lines(source, "Override.swift"), [(13, "duplicate-leaf"), (24, "duplicate-leaf")]
        )

    def test_objc_duplicates_are_still_flagged(self) -> None:
        source = (
            f"class Shell {{\n    @objc func tap{HELPER_BODY}}}\n\n"
            f"class Other {{\n    @objc func tap{HELPER_BODY}}}\n"
        )
        self.assertEqual(dup_lines(source, "Objc.swift"), [(13, "duplicate-leaf")])


if __name__ == "__main__":
    unittest.main()
