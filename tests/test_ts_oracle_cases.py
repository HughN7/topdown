"""Runs the TS/JS oracle cases (`tests/test_ts_oracle_cases.mjs`) under `node --test`."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CASES_FILE = ROOT_DIR / "tests" / "test_ts_oracle_cases.mjs"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestTypeScriptOracleCases(unittest.TestCase):
    def test_node_cases_pass_against_the_unified_cli(self) -> None:
        env = {**os.environ, "TOPDOWN_PYTHON": sys.executable, "PYTHONPATH": str(ROOT_DIR)}
        proc = subprocess.run(
            ["node", "--test", str(CASES_FILE)],
            cwd=str(ROOT_DIR),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout[-4000:] + proc.stderr[-2000:])
        self.assertIn("# fail 0", proc.stdout.replace("ℹ", "#"))


if __name__ == "__main__":
    unittest.main()
