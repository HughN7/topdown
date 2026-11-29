"""`check --changed` reports only findings new since the ref (Task 3.9, spec 11.6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY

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


class ChangedDiffTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        (self.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
        self._git("init", "-q")

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def _commit_all(self) -> None:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")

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
        self._write("a.py", ORDER_BAD)
        self._commit_all()
        self._write("a.py", ORDER_BAD + "\n\nLIMIT = 3\n")
        code, body, _ = self._check()
        self.assertEqual(code, 0)
        self.assertEqual(body["preexisting"], 2)
        self.assertEqual(body["since"], "HEAD")
        self.assertEqual(body["violations"], [])

    def test_changed_reports_new(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
        self._write("a.py", ORDER_BAD)
        code, body, _ = self._check()
        self.assertEqual(code, 1)
        self.assertEqual(body["preexisting"], 1)
        self.assertEqual([row["rule"] for row in body["violations"]], ["CANON-01"])

    def test_changed_untracked_all_new(self) -> None:
        self._write("seed.py", ORDER_GOOD)
        self._commit_all()
        self._write("fresh.py", ORDER_BAD)
        code, body, _ = self._check()
        self.assertEqual(code, 1)
        self.assertEqual(body["preexisting"], 0)
        self.assertEqual({row["path"] for row in body["violations"]}, {"fresh.py"})
        self.assertEqual(len(body["violations"]), 2)

    def test_changed_explicit_ref_diffs_against_that_ref(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
        self._write("a.py", ORDER_BAD)
        self._commit_all()
        code, body, _ = self._check("--changed=HEAD~1")
        self.assertEqual(code, 1)
        self.assertEqual(body["since"], "HEAD~1")
        self.assertEqual(len(body["violations"]), 1)

    def test_changed_introduced_syntax_error_blocks(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
        self._write("a.py", SYNTAX_BROKEN)
        code, _, err = self._check()
        self.assertEqual(code, 1)
        self.assertIn("introduced by this edit", err)

    def test_changed_preexisting_syntax_error_is_partial_notice(self) -> None:
        self._write("a.py", SYNTAX_BROKEN)
        self._commit_all()
        self._write("a.py", SYNTAX_BROKEN + "\n\nLIMIT = 3\n")
        code, _, err = self._check()
        self.assertEqual(code, 2)
        self.assertIn("pre-existing syntax error", err)

    def test_changed_with_write_baseline_is_a_usage_error(self) -> None:
        self._write("a.py", ORDER_GOOD)
        self._commit_all()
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
        self.assertIn("--changed cannot be combined with --write-baseline", result.stderr)
        self.assertFalse((self.root / "b.json").exists())


if __name__ == "__main__":
    unittest.main()
