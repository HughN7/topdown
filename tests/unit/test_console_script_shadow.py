"""A root `types.py` breaks `python -m topdown` (the current folder is searched first and the
interpreter dies before topdown loads), but the `topdown` console script still works there."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ConsoleScriptShadowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.console = Path(sys.executable).with_name("topdown")
        if not self.console.exists():
            self.skipTest("the topdown console script is not installed next to this interpreter")
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        (self.root / "types.py").write_text("x = 3\n", encoding="utf-8")  # one finding: scanned
        (self.root / "app.py").write_text("def add(a: int) -> int:\n    return a\n", "utf-8")

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.console), *args],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_version_works_with_a_root_types_py(self) -> None:
        result = self._run("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("topdown", result.stdout)

    def test_check_works_with_a_root_types_py(self) -> None:
        result = self._run("check", ".")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("types.py", result.stdout)
        self.assertNotIn("Could not import", result.stderr)
