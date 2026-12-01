"""new_blocks: block findings absent at --since are new; matching ones are only counted."""

import unittest

from topdown.core.audit.blocks import new_blocks
from topdown.core.models import Violation


def _found(path: str, rule: str, symbol: str, level: str = "block", line: int = 1) -> Violation:
    return Violation(path, line, rule, "message", level=level, symbol=symbol)  # type: ignore[arg-type]


class NewBlocksTests(unittest.TestCase):
    def test_a_block_absent_before_is_new(self) -> None:
        fresh, old = new_blocks([_found("a.py", "LLM-06", "f")], [])
        self.assertEqual([block.rule for block in fresh], ["LLM-06"])
        self.assertEqual(old, 0)

    def test_a_matching_block_is_counted_not_listed_even_if_the_line_moved(self) -> None:
        fresh, old = new_blocks(
            [_found("a.py", "LLM-06", "f", line=9)], [_found("a.py", "LLM-06", "f")]
        )
        self.assertEqual((fresh, old), ((), 1))

    def test_each_earlier_block_cancels_only_one(self) -> None:
        now = [_found("a.py", "LLM-06", "f"), _found("a.py", "LLM-06", "f")]
        fresh, old = new_blocks(now, [_found("a.py", "LLM-06", "f")])
        self.assertEqual((len(fresh), old), (1, 1))

    def test_warn_findings_are_ignored_on_both_sides(self) -> None:
        fresh, old = new_blocks([_found("a.py", "LLM-06", "f", "warn")], [_found("b.py", "X", "g")])
        self.assertEqual((fresh, old), ((), 0))

    def test_a_different_path_or_symbol_is_new(self) -> None:
        then = [_found("a.py", "LLM-06", "f")]
        self.assertEqual(len(new_blocks([_found("b.py", "LLM-06", "f")], then)[0]), 1)
        self.assertEqual(len(new_blocks([_found("a.py", "LLM-06", "g")], then)[0]), 1)


if __name__ == "__main__":
    unittest.main()
