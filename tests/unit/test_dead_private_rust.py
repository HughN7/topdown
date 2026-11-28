"""LLM-06/dead-private in single-file evaluation skips Rust files that declare child modules."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules import llm06_debt
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()


def dead_private(source: str, path: str = "src/lib.rs") -> list[Violation]:
    parsed = build_parsed_file(source, path, path)
    found = evaluate_parsed_file(parsed, DEFAULT, block_rules=llm06_debt.BLOCK_RULES, file_rules=())
    return [violation for violation in found if violation.category == "dead-private"]


class DeadPrivateRustChildModTests(unittest.TestCase):
    def test_child_mod_file_skipped(self) -> None:
        self.assertEqual(dead_private("mod child;\nfn helper() {}\n"), [])

    def test_no_child_mod_still_flags(self) -> None:
        flagged = dead_private("fn helper() {}\n")
        self.assertEqual([violation.message.split("'")[1] for violation in flagged], ["helper"])

    def test_inline_mod_body_still_flags(self) -> None:
        flagged = dead_private("mod child {}\nfn helper() {}\n")
        self.assertEqual([violation.message.split("'")[1] for violation in flagged], ["helper"])


if __name__ == "__main__":
    unittest.main()
