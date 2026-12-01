"""F3: a protocol requirement's escape-bag message names the type it lets through.

The line and level assertions for requirements (and their implementations) are rows in the
per-language test_imposition_table_*.py modules. Only the message wording is checked here.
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


class SwiftRequirementMessageTests(unittest.TestCase):
    def test_protocol_requirement_escape_message_names_any(self) -> None:
        escape = [
            violation
            for violation in check_source(WIDE_SWIFT, "Wide.swift")
            if violation.category == "escape-bag"
        ]
        self.assertEqual([violation.line for violation in escape], [2])
        self.assertIn("Any", escape[0].message)


if __name__ == "__main__":
    unittest.main()
