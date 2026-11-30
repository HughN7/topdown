"""F3: CANON-03 arity and escape-bag judge a protocol or trait requirement where its signature is
chosen. The implementing method stays exempt (its signature is imposed by the requirement).
"""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source

NINE_PARAMS = (
    "alpha: Int, beta: Int, gamma: Int, delta: Int, eps: Int, zeta: Int, eta: Int, theta: Int"
)
WIDE_SWIFT = (
    "protocol Wide {\n"
    f"    func configure({NINE_PARAMS}, iota: Any)\n"
    "}\n"
    "\n"
    "struct Impl: Wide {\n"
    f"    func configure({NINE_PARAMS}, iota: Any) {{\n"
    "        _ = alpha\n"
    "    }\n"
    "}\n"
)
NINE_RUST = (
    "alpha: u32, beta: u32, gamma: u32, delta: u32, eps: u32, zeta: u32, eta: u32, theta: u32"
)
WIDE_RUST = (
    "trait Wide {\n"
    f"    fn configure(&self, {NINE_RUST}, iota: Box<dyn Any>);\n"
    "}\n"
    "\n"
    "struct Impl;\n"
    "\n"
    "impl Wide for Impl {\n"
    f"    fn configure(&self, {NINE_RUST}, iota: Box<dyn Any>) {{\n"
    "    }\n"
    "}\n"
)
DEFAULT_SWIFT = (
    "protocol Wide {\n"
    f"    func configure({NINE_PARAMS}, iota: Any)\n"
    "}\n"
    "\n"
    "extension Wide {\n"
    f"    func configure({NINE_PARAMS}, iota: Any) {{\n"
    "        _ = alpha\n"
    "    }\n"
    "}\n"
)
DEFAULT_RUST = (
    f"trait Wide {{\n    fn configure(&self, {NINE_RUST}, iota: Box<dyn Any>) {{\n    }}\n}}\n"
)
DEEP_RUST = (
    "trait Deep {\n"
    "    fn go(&self, a: u32) -> u32 {\n"
    "        if a > 1 { if a > 2 { if a > 3 { if a > 4 { if a > 5 { return a; } } } } }\n"
    "        0\n"
    "    }\n"
    "}\n"
)
PLAIN_SWIFT = (
    "struct Plain {\n"
    f"    func configure({NINE_PARAMS}, iota: Any) {{\n"
    "        _ = alpha\n"
    "    }\n"
    "}\n"
)


# [L0] Lines Of Arity And Escape-Bag Findings For One Source
def _implementation_lines(source: str, path: str) -> list[int]:
    return [line for cat in ("arity", "escape-bag") for line, _ in findings(source, path, cat)]


# [L0] Findings Of One Category For One Source, Using The Default Rule Set
def findings(source: str, path: str, category: str) -> list[tuple[int, str]]:
    return [
        (violation.line, violation.message)
        for violation in check_source(source, path)
        if violation.category == category
    ]


class SwiftRequirementTests(unittest.TestCase):
    def test_protocol_requirement_arity_is_flagged_at_the_declaration(self) -> None:
        arity = findings(WIDE_SWIFT, "Wide.swift", "arity")
        self.assertEqual([line for line, _ in arity], [2])

    def test_protocol_requirement_escape_bag_is_flagged_at_the_declaration(self) -> None:
        escape = findings(WIDE_SWIFT, "Wide.swift", "escape-bag")
        self.assertEqual([line for line, _ in escape], [2])
        self.assertIn("Any", escape[0][1])

    def test_implementation_stays_exempt(self) -> None:
        lines = _implementation_lines(WIDE_SWIFT, "Wide.swift")
        self.assertNotIn(6, lines)
        self.assertEqual(lines, [2, 2])

    def test_extension_default_of_a_requirement_is_flagged_once(self) -> None:
        arity = findings(DEFAULT_SWIFT, "Wide.swift", "arity")
        escape = findings(DEFAULT_SWIFT, "Wide.swift", "escape-bag")
        self.assertEqual([line for line, _ in arity], [6])
        self.assertEqual([line for line, _ in escape], [6])

    def test_same_signature_on_a_plain_struct_is_still_flagged(self) -> None:
        self.assertEqual([line for line, _ in findings(PLAIN_SWIFT, "Plain.swift", "arity")], [2])


class RustRequirementTests(unittest.TestCase):
    def test_trait_requirement_arity_is_flagged_at_the_declaration(self) -> None:
        arity = findings(WIDE_RUST, "src/wide.rs", "arity")
        self.assertEqual([line for line, _ in arity], [2])

    def test_trait_requirement_escape_bag_is_flagged_at_the_declaration(self) -> None:
        escape = findings(WIDE_RUST, "src/wide.rs", "escape-bag")
        self.assertEqual([line for line, _ in escape], [2])

    def test_trait_implementation_stays_exempt(self) -> None:
        lines = _implementation_lines(WIDE_RUST, "src/wide.rs")
        self.assertNotIn(8, lines)
        self.assertEqual(lines, [2, 2])

    def test_trait_default_method_is_flagged_once_at_the_trait(self) -> None:
        self.assertEqual([n for n, _ in findings(DEFAULT_RUST, "src/wide.rs", "arity")], [2])
        self.assertEqual([n for n, _ in findings(DEFAULT_RUST, "src/wide.rs", "escape-bag")], [2])

    def test_trait_default_method_body_meets_the_other_rules(self) -> None:
        cats = {v.category for v in check_source(DEEP_RUST, "src/deep.rs")}
        self.assertIn("nesting-max", cats)


if __name__ == "__main__":
    unittest.main()
