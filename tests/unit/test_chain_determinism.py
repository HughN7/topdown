"""CANON-01 chain lengths and findings must not depend on PYTHONHASHSEED (set iteration order)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
SEEDS = range(10)

# Four functions, one cycle B -> C -> D -> B, reached from A. Under some hash seeds the old
# unsorted walk reported A->B as 1 or 3; the seed must not decide it.
WALK_SNIPPET = """
from topdown.core.rules.canon01_chains import compute_all_pairs_longest_paths
A, B, C, D = ("A", 1), ("B", 2), ("C", 3), ("D", 4)
graph = {A: {B, C}, B: {C}, C: {D}, D: {B}}
dist = compute_all_pairs_longest_paths([A, B, C, D], graph)
print(sorted(dist.items()), sorted(dist.unknown))
"""

# Seven functions with a cycle. On the unsorted base, `fn_b` reports "height 5" under
# PYTHONHASHSEED=0 and "height 4" under 3, so `check --json` changed with the seed.
CYCLIC_MODULE = """# [L1] Node 0
def fn_a():
    fn_e()

# [L0] Node 1
def fn_b():
    fn_a(); fn_g(); fn_f()

# [L3] Node 2
def fn_c():
    fn_f(); fn_a()

# [L0] Node 3
def fn_d():
    fn_b(); fn_a(); fn_f()

# [L1] Node 4
def fn_e():
    fn_d(); fn_a()

# [L0] Node 5
def fn_f():
    fn_a()

# [L1] Node 6
def fn_g():
    fn_d(); fn_a(); fn_e()
"""


# [L1] Run `python ARGS` In A Fresh Interpreter Under One Hash Seed; Return Its Stdout
def _stdout_under_seed(args: list[str], seed: int) -> str:
    env = {**os.environ, "PYTHONHASHSEED": str(seed)}
    proc = subprocess.run(
        [sys.executable, *args],
        cwd=ROOT_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode not in (0, 1) or not proc.stdout:
        raise AssertionError(f"seed {seed} failed: {proc.stderr[-500:]}")
    return proc.stdout


# [L1] Map Each Seed To Its Stdout; Equal Outputs Mean The Seed Did Not Matter
def _outputs_by_seed(args_for_seed: list[str]) -> dict[int, str]:
    return {seed: _stdout_under_seed(args_for_seed, seed) for seed in SEEDS}


class ChainDeterminismTests(unittest.TestCase):
    def test_walk_lengths_are_the_same_under_every_hash_seed(self) -> None:
        outputs = _outputs_by_seed(["-c", WALK_SNIPPET])
        self.assertEqual(
            len(set(outputs.values())),
            1,
            f"walk output depends on PYTHONHASHSEED: {sorted(set(outputs.values()))}",
        )

    def test_check_json_is_the_same_under_every_hash_seed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            fixture = Path(tmp_dir) / "mod_cycle.py"
            fixture.write_text(CYCLIC_MODULE, encoding="utf-8")
            outputs = _outputs_by_seed(["-m", "topdown", "check", "--json", str(fixture)])
        self.assertEqual(
            len(set(outputs.values())),
            1,
            "check --json depends on PYTHONHASHSEED",
        )


if __name__ == "__main__":
    unittest.main()
