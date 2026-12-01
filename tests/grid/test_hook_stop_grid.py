"""The generated Stop/hook grid (Wave 9 Item 2, lane L5): real temp repos, one test per cell.

Runs only with TOPDOWN_SLOW=1, or with TOPDOWN_GRID_SAMPLE=N (a deterministic random sample of N
cells; a non-number means 40). Each cell asserts: (1) a block finding that no approved base holds
makes Stop exit 2 or print a line naming why not; (2) the edit hook never exits 0 with empty
output on that file.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from tests.grid import _axes, _run
from tests.grid._known import KNOWN_FAILURES

DEFAULT_SAMPLE = 40


def selected_cells() -> list[_axes.Cell]:
    cells = _axes.all_cells()
    raw = os.environ.get("TOPDOWN_GRID_SAMPLE")
    if raw is not None:
        count = int(raw) if raw.strip().isdigit() else DEFAULT_SAMPLE
        return _axes.sample(cells, count)
    return cells if os.environ.get("TOPDOWN_SLOW") == "1" else []


CELLS = selected_cells()


class StopGridTests(unittest.TestCase):
    results: dict[str, dict] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not CELLS:
            raise unittest.SkipTest("set TOPDOWN_SLOW=1 (or TOPDOWN_GRID_SAMPLE=N) to run the grid")
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.results = _run.run_cells(Path(holder.name).resolve(), CELLS)

    def test_axes_counts(self) -> None:
        self.assertEqual(len(_axes.all_cells()), 1280)


def _make_test(cell: _axes.Cell):
    def check(self: StopGridTests) -> None:
        failures = _run.judge(cell, self.results[cell.name])
        self.assertEqual(failures, [], cell.name)

    return unittest.expectedFailure(check) if cell.name in KNOWN_FAILURES else check


for _cell in CELLS:
    setattr(StopGridTests, f"test_{_cell.name}", _make_test(_cell))


if __name__ == "__main__":
    unittest.main()
