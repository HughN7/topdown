"""Second killer for the hook report cap: the boundary between "fits" and "one line too many"."""

from __future__ import annotations

import unittest

from topdown.shell.hook_report import cap_lines


class CapBoundaryTests(unittest.TestCase):
    def test_exactly_the_cap_fits_and_one_more_line_is_trimmed(self) -> None:
        self.assertEqual(cap_lines(["a", "b", "c"], 3, "more"), ["a", "b", "c"])
        self.assertEqual(cap_lines(["a", "b", "c", "d"], 3, "more"), ["a", "b", "c", "more"])
