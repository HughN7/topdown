"""`check --changed` reports only findings new since the ref (Task 3.9, spec 11.6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.check_options import CHANGED_WITH_WRITE_BASELINE

REPO_ROOT = Path(__file__).resolve().parents[2]
ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
SYNTAX_BROKEN = "def broken(:\n    return 1\n"


class ChangedDiffTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("topdown.toml", "require_tier_tags = false\n")

    def _check(self, flag: str = "--changed") -> tuple[int, dict[str, object], str]:
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
        result = subprocess.run(
            [sys.executable, "-m", "topdown", "check", "--json", flag, "."],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        body = json.loads(result.stdout) if result.stdout.strip() else {}
        return result.returncode, body, result.stderr

    def test_changed_hides_preexisting(self) -> None:
        self.write("a.py", ORDER_BAD)
        self.commit_all()
        self.write("a.py", ORDER_BAD + "\n\nLIMIT = 3\n")
        code, body, _ = self._check()
        self.assertEqual(code, 0)
        self.assertEqual(body["preexisting"], 2)
        self.assertEqual(body["since"], "HEAD")
        self.assertEqual(body["violations"], [])

    def test_changed_reports_new(self) -> None:
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        self.write("a.py", ORDER_BAD)
        code, body, _ = self._check()
        self.assertEqual(code, 1)
        self.assertEqual(body["preexisting"], 1)
        self.assertEqual([row["rule"] for row in body["violations"]], ["CANON-01"])

    def test_changed_untracked_all_new(self) -> None:
        self.write("seed.py", ORDER_GOOD)
        self.commit_all()
        self.write("fresh.py", ORDER_BAD)
        code, body, _ = self._check()
        self.assertEqual(code, 1)
        self.assertEqual(body["preexisting"], 0)
        self.assertEqual({row["path"] for row in body["violations"]}, {"fresh.py"})
        self.assertEqual(len(body["violations"]), 2)

    def test_changed_explicit_ref_diffs_against_that_ref(self) -> None:
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        self.write("a.py", ORDER_BAD)
        self.commit_all()
        code, body, _ = self._check("--changed=HEAD~1")
        self.assertEqual(code, 1)
        self.assertEqual(body["since"], "HEAD~1")
        self.assertEqual(len(body["violations"]), 1)

    def test_changed_introduced_syntax_error_blocks(self) -> None:
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        self.write("a.py", SYNTAX_BROKEN)
        code, _, err = self._check()
        self.assertEqual(code, 1)
        self.assertIn("introduced by this edit", err)

    def test_changed_preexisting_syntax_error_is_partial_notice(self) -> None:
        self.write("a.py", SYNTAX_BROKEN)
        self.commit_all()
        self.write("a.py", SYNTAX_BROKEN + "\n\nLIMIT = 3\n")
        code, _, err = self._check()
        self.assertEqual(code, 2)
        self.assertIn("pre-existing syntax error", err)

    def test_changed_with_write_baseline_is_a_usage_error(self) -> None:
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
        command = ["check", "--changed", "--write-baseline", "b.json", "."]
        result = subprocess.run(
            [sys.executable, "-m", "topdown", *command],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(CHANGED_WITH_WRITE_BASELINE, result.stderr)
        self.assertFalse((self.root / "b.json").exists())


if __name__ == "__main__":
    unittest.main()
