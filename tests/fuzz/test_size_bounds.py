"""Fuzz 3: size and time bounds. Huge files and dense call graphs must finish inside a budget.

Measured baselines (Apple M-series, 2026-12-01, in-process parse plus every rule):
- 20k-line file of ~200 functions per language: 1.5 to 2.9 s. Budget 15 s (5x margin).
- Dense acyclic call graph, 3 callees each: 20 fns 0.3 s, 22 fns 1.0 s, 24 fns 3.4 s,
  30 fns more than 60 s (about x10 per 4 more functions: `compute_chain_depth` / `deepest_chain`
  walk every simple path).
- 10k two-line functions (30k lines): 55 s. Cost grows with the square of the function count.
"""

from __future__ import annotations

import subprocess
import time
import unittest

from tests.fuzz._big import SHAPES, big_file, dense_call_graph, tiny_functions
from tests.fuzz._cli import TempRepo
from tests.support.hypothesis_profiles import SLOW, skip_unless_slow

FILE_BUDGET_SECONDS = 15.0
DENSE_BUDGET_SECONDS = 6.0
TINY_BUDGET_SECONDS = 20.0
SMALL_DENSE = (16, 3)


# [L1] Seconds `topdown check` takes on `source` as `mod{suffix}`; the run is killed at `budget`
def timed_check(suffix: str, source: str, budget: float) -> float:
    repo = TempRepo(config="require_tier_tags = false\n")
    try:
        repo.write(f"mod{suffix}", source)
        started = time.monotonic()
        proc = repo.run(["check", f"mod{suffix}"], timeout=budget)
        elapsed = time.monotonic() - started
    finally:
        repo.close()
    assert proc.returncode in (0, 1), f"exit {proc.returncode}: {proc.stderr[-300:]}"
    assert "Traceback" not in proc.stderr, proc.stderr[-600:]
    return elapsed


class SizeBounds(unittest.TestCase):
    def test_20k_line_file_per_language_finishes_in_budget(self) -> None:
        """Python only by default; every supported language with TOPDOWN_SLOW=1."""
        for suffix in SHAPES if SLOW else (".py",):
            with self.subTest(suffix=suffix):
                source = big_file(suffix, 20_000)
                self.assertGreaterEqual(len(source.splitlines()), 20_000)
                elapsed = timed_check(suffix, source, FILE_BUDGET_SECONDS)
                self.assertLess(elapsed, FILE_BUDGET_SECONDS)

    def test_moderate_dense_call_graph_finishes_fast(self) -> None:
        for suffix in (".py", ".ts"):
            with self.subTest(suffix=suffix):
                source = dense_call_graph(suffix, *SMALL_DENSE)
                self.assertLess(timed_check(suffix, source, DENSE_BUDGET_SECONDS), 3.0)

    @unittest.expectedFailure  # FINDING: exponential call-chain walk (see module docstring)
    def test_dense_call_graph_of_30_functions_finishes_in_budget(self) -> None:
        # 30 functions, each calling the next 3 (an acyclic graph with ~10^8 simple paths).
        source = dense_call_graph(".py", 30, 3)
        try:
            timed_check(".py", source, DENSE_BUDGET_SECONDS)
        except subprocess.TimeoutExpired:
            self.fail(f"dense 30-function graph exceeded {DENSE_BUDGET_SECONDS}s")

    @skip_unless_slow
    @unittest.expectedFailure  # FINDING: cost grows with the square of the function count
    def test_10k_tiny_functions_finish_in_budget(self) -> None:
        try:
            timed_check(".py", tiny_functions(".py", 10_000), TINY_BUDGET_SECONDS)
        except subprocess.TimeoutExpired:
            self.fail(f"10k tiny functions exceeded {TINY_BUDGET_SECONDS}s")


if __name__ == "__main__":
    unittest.main()
