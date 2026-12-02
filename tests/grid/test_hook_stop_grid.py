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
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.grid import _axes, _run
from tests.grid._known import KNOWN_FAILURES

DEFAULT_SAMPLE = 40


def sample_count(raw: str) -> int:
    return int(raw) if raw.strip().isdigit() else DEFAULT_SAMPLE


def selected_cells() -> list[_axes.Cell]:
    cells = _axes.all_cells()
    raw = os.environ.get("TOPDOWN_GRID_SAMPLE")
    if raw is not None:
        seed = _axes.default_seed()
        print(f"grid seed: {seed}")  # Why: a failing sample can be rerun with the same seed
        return _axes.sample(cells, sample_count(raw), seed)
    return cells if os.environ.get("TOPDOWN_SLOW") == "1" else []


def rerun_hint() -> str:
    """How to draw the same sample again, or "" for the full grid (which needs no seed)."""
    raw = os.environ.get("TOPDOWN_GRID_SAMPLE")
    if raw is None:
        return ""
    count = sample_count(raw)
    return f"rerun: TOPDOWN_GRID_SAMPLE={count} {_axes.GRID_SEED_ENV}={_axes.default_seed()}"


CELLS = selected_cells()
# Why: read once, with the sample, so the hint names the seed that actually drew it
RERUN_HINT = rerun_hint()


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


def _make_test(cell: _axes.Cell, hint: str):
    message = f"{cell.name} ({hint})" if hint else cell.name

    def check(self: StopGridTests) -> None:
        failures = _run.judge(cell, self.results[cell.name])
        self.assertEqual(failures, [], message)

    return unittest.expectedFailure(check) if cell.name in KNOWN_FAILURES else check


for _cell in CELLS:
    setattr(StopGridTests, f"test_{_cell.name}", _make_test(_cell, RERUN_HINT))


class GridSeedTests(unittest.TestCase):
    """The sample is seeded, the seed is printed, and the same seed picks the same cells."""

    def setUp(self) -> None:
        self.cells = _axes.all_cells()

    def test_sample_changes_with_seed_and_prints_it(self) -> None:
        self.assertNotEqual(_axes.sample(self.cells, 40, 1), _axes.sample(self.cells, 40, 2))
        env = {"TOPDOWN_GRID_SAMPLE": "40", "TOPDOWN_GRID_SEED": "7"}
        out = StringIO()
        with mock.patch.dict(os.environ, env), redirect_stdout(out):
            selected_cells()
        self.assertEqual(out.getvalue().count("grid seed: 7"), 1)

    def test_same_seed_same_cells(self) -> None:
        self.assertEqual(_axes.sample(self.cells, 40, 5), _axes.sample(self.cells, 40, 5))

    def test_env_seed_beats_date(self) -> None:
        with mock.patch.dict(os.environ, {"TOPDOWN_GRID_SEED": "99"}):
            self.assertEqual(_axes.default_seed(), 99)
            self.assertEqual(_axes.sample(self.cells, 40), _axes.sample(self.cells, 40, 99))

    def test_failing_sample_message_names_the_rerun_seed(self) -> None:
        cell = next(item for item in self.cells if item.name not in KNOWN_FAILURES)
        env = {"TOPDOWN_GRID_SAMPLE": "40", "TOPDOWN_GRID_SEED": "7"}
        with mock.patch.dict(os.environ, env):
            hint = rerun_hint()
            with mock.patch.object(_run, "judge", return_value=["boom"]):
                check = _make_test(cell, hint)
                case = StopGridTests("test_axes_counts")
                case.results = {cell.name: {}}
                with self.assertRaises(AssertionError) as caught:
                    check(case)
        self.assertIn("TOPDOWN_GRID_SAMPLE=40 TOPDOWN_GRID_SEED=7", str(caught.exception))

    def test_full_grid_has_no_rerun_hint(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("TOPDOWN_GRID_SAMPLE", None)
            self.assertEqual(rerun_hint(), "")

    def test_non_numeric_seed_falls_back_to_the_utc_date(self) -> None:
        with mock.patch.dict(os.environ, {"TOPDOWN_GRID_SEED": "abc"}):
            today = datetime.now(timezone.utc).date()
            expected = today.year * 10000 + today.month * 100 + today.day
            self.assertEqual(_axes.default_seed(), expected)


if __name__ == "__main__":
    unittest.main()
