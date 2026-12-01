"""Property 8 (slow): git operations that keep the tree text never change Stop's exit code."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.support.hypothesis_profiles import require_hypothesis, skip_unless_slow, slow_examples

require_hypothesis()

from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.shell.trust import write_trust  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
CLEAN = "def total(value: int) -> int:\n    return value\n"
NESTED = "def total(value: int) -> int:\n    return (1 if value else 2) if value else 3\n"
EDITS = st.sampled_from((CLEAN, NESTED))  # the working tree text: passes, or a new block finding
OPERATIONS = (
    "add",
    "reset",
    "commit",
    "empty_commit",
    "amend",
    "stash_pop",
    "new_branch",
    "detach",
)


class StopRepo:
    """A temp git repo with one committed clean file, a trust point, and the tree edited."""

    def __init__(self, tree_text: str) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name).resolve()
        self.git("init", "-q", "-b", "main")
        (self.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
        (self.root / "a.py").write_text(CLEAN, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        write_trust(self.root)
        (self.root / "a.py").write_text(tree_text, encoding="utf-8")
        self.branches = 0

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *args], cwd=self.root, check=False, capture_output=True
        )

    def apply(self, operation: str) -> None:
        self.branches += 1
        steps = {
            "add": [("add", "-A")],
            "reset": [("reset", "-q")],
            "commit": [("add", "-A"), ("commit", "-q", "--allow-empty", "-m", "wip")],
            "empty_commit": [("commit", "-q", "--allow-empty", "-m", "empty")],
            "amend": [("commit", "-q", "--allow-empty", "--amend", "-m", "amended")],
            "stash_pop": [("stash", "push", "-q", "-u"), ("stash", "pop", "-q")],
            "new_branch": [("switch", "-q", "-c", f"work{self.branches}")],
            "detach": [("checkout", "-q", "--detach")],
        }[operation]
        for step in steps:
            self.git(*step)

    def stop_code(self) -> int:
        body = '{"hook_event_name": "Stop", "cwd": "%s"}' % self.root
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        proc = subprocess.run(
            [sys.executable, "-m", "topdown", "hook", "--event", "stop"],
            cwd=self.root,
            input=body,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return proc.returncode

    def close(self) -> None:
        self._temp.cleanup()


@skip_unless_slow
class StopExitCodeProperty(unittest.TestCase):
    @settings(max_examples=slow_examples(6, 40))
    @given(EDITS, st.lists(st.sampled_from(OPERATIONS), min_size=1, max_size=4))
    def test_text_preserving_git_operations_keep_the_exit_code(self, tree, operations) -> None:
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()}):
            repo = StopRepo(tree)
            try:
                expected = repo.stop_code()
                for operation in operations:
                    repo.apply(operation)
                    self.assertEqual(repo.stop_code(), expected, f"after {operation}")
            finally:
                repo.close()


if __name__ == "__main__":
    unittest.main()
