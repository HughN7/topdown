"""M1.8: deepest_chain is a deterministic longest-path walk over a member call graph.

The call-depth findings themselves (messages, exempt starts, other-type calls) are rows in the
per-language test_imposition_table_*.py modules.
"""

from __future__ import annotations

import unittest

from topdown.core.rules.canon01_tiers import deepest_chain


class MemberCallDepthTests(unittest.TestCase):
    def test_deepest_chain_is_deterministic(self) -> None:
        graph = {
            ("a", 1): {("c", 3), ("b", 2)},
            ("b", 2): {("d", 4)},
            ("c", 3): {("d", 4)},
            ("d", 4): set(),
        }
        self.assertEqual(deepest_chain(("a", 1), graph), (("a", 1), ("b", 2), ("d", 4)))


if __name__ == "__main__":
    unittest.main()
