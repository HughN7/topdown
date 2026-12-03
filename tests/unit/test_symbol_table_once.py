"""Attaching symbols builds the per-line table once per file, not once per finding."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.unit._oracle import check_source
from topdown.core.ir import unit_symbols


class SymbolTableOnceTests(unittest.TestCase):
    def test_table_builds_do_not_grow_with_the_number_of_findings(self) -> None:
        few, many = self._builds(2), self._builds(40)
        self.assertGreater(few, 0)
        self.assertEqual(few, many)

    def _builds(self, functions: int) -> int:
        source = "\n\n".join(f"def make_{n}(q):\n    return q\n" for n in range(functions))
        real = unit_symbols._starting_here
        with mock.patch.object(unit_symbols, "_starting_here", side_effect=real) as spy:
            found = check_source(source, "pkg/mod.py", None)
        self.assertGreaterEqual(len(found), functions)
        return spy.call_count


if __name__ == "__main__":
    unittest.main()
