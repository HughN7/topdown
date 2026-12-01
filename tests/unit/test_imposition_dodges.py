"""Signature-family lookup stays linear in file size: a 2,000-function file resolves in time.

The imposition and dodge cases themselves are rows in the per-language test_imposition_table_*.py
modules. This is a timing check, so it stays an ordinary test.
"""

from __future__ import annotations

import time
import unittest

from topdown.core.roles.imposed_signatures import imposition_of

from ._oracle import parse

SEVEN_PARAMS = "alpha, beta, gamma, delta, eps, zeta, eta"
LIMIT_BUDGET_SECONDS = 1.5
BIG_FILE_FUNCTIONS = 2000


class SignatureFamilyIndexTests(unittest.TestCase):
    def test_family_index_is_linear_in_file_size(self) -> None:
        body = "".join(
            f"def fn_{index}({SEVEN_PARAMS}):\n    return alpha\n"
            for index in range(BIG_FILE_FUNCTIONS)
        )
        block = parse(body, "big.py").blocks[0]
        started = time.perf_counter()
        for entry in (*block.top_functions, *block.member_functions):
            imposition_of(block, entry.node)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, LIMIT_BUDGET_SECONDS)


if __name__ == "__main__":
    unittest.main()
