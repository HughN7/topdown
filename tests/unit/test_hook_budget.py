"""Hook time budget: a spent budget degrades the verdict, names what was skipped, and never reads as
clean (Task 1.6, spec 7.1.3, 11.10)."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.core.hook_config import Deadline, expired
from topdown.core.report.fieldstats import PARTIAL_OUTCOME
from topdown.shell.hook import run_hook_payload
from topdown.shell.hook_diff import DEGRADED_NOTICE, HEAD_PHASE

ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
TINY_BUDGET = "require_tier_tags = false\n\n[hook]\nbudget_ms = 1\n"
DEFAULT_BUDGET = "require_tier_tags = false\n"


class DeadlineTests(unittest.TestCase):
    def test_expired_only_once_allowance_is_used(self) -> None:
        deadline = Deadline(10.0, 0.5)
        self.assertFalse(expired(deadline, 10.4))
        self.assertTrue(expired(deadline, 10.5))


class HookBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _repo_with_new_block(self, toml_text: str) -> Path:
        """A repo whose HEAD is clean, with a working-copy edit that adds an order block."""
        (self.root / "topdown.toml").write_text(toml_text, encoding="utf-8")
        target = self.root / "a.py"
        target.write_text(ORDER_GOOD, encoding="utf-8")
        self._git("init", "-q")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        target.write_text(ORDER_BAD, encoding="utf-8")
        return target

    def _hook_with_clock(self, target: Path, clock: Iterator[float]) -> tuple[int, str, str]:
        payload = json.dumps(
            {"tool_input": {"file_path": str(target)}, "hookEventName": "PostToolUse"}
        )
        out, err = io.StringIO(), io.StringIO()
        patches = (
            mock.patch("topdown.shell.hook_report.monotonic", side_effect=clock),
            mock.patch("topdown.shell.hook_diff.monotonic", side_effect=clock),
        )
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_hook_payload(payload)
        return code, out.getvalue(), err.getvalue()

    def test_budget_exceeded_reports_partial(self) -> None:
        target = self._repo_with_new_block(TINY_BUDGET)
        # Each clock reading is a second later, so the budget is spent before the HEAD comparison.
        code, out, err = self._hook_with_clock(target, itertools.count(0.0, 1.0))
        self.assertEqual(code, 0, err)
        self.assertIn("partial", err)
        self.assertIn("HEAD comparison", err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(DEGRADED_NOTICE.format(path=target, phase=HEAD_PHASE), context)
        self.assertIn("CANON-01/order", context)

    def test_within_budget_no_notice(self) -> None:
        target = self._repo_with_new_block(DEFAULT_BUDGET)
        code, _, err = self._hook_with_clock(target, itertools.repeat(0.0))
        self.assertEqual(code, 2, err)
        self.assertNotIn(PARTIAL_OUTCOME, err)

    def test_outline_skipped_still_blocks_new(self) -> None:
        target = self._repo_with_new_block(TINY_BUDGET)
        # Readings: hook start, HEAD check (still within budget), then the outline check (spent).
        clock = itertools.chain([0.0, 0.0], itertools.repeat(9.0))
        code, _, err = self._hook_with_clock(target, clock)
        self.assertEqual(code, 2, err)
        self.assertIn("partial", err)
        self.assertIn("skipped: outline", err)
        self.assertNotIn(HEAD_PHASE, err)
        self.assertNotIn("Module outline:", err)
        self.assertTrue(any(line.startswith("block ") for line in err.splitlines()), err)


if __name__ == "__main__":
    unittest.main()
