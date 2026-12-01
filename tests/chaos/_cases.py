"""Shared test-case plumbing for the chaos suite: slow gating, temp repos, and the judge."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from tests.chaos import _world as world

SLOW = os.environ.get("TOPDOWN_SLOW") == "1"
SLOW_REASON = "set TOPDOWN_SLOW=1 to run the slow chaos tests"
POSIX_ONLY = unittest.skipIf(sys.platform == "win32", "needs a POSIX shell shim, chmod or signals")
slow = unittest.skipUnless(SLOW, SLOW_REASON)


def is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


class ChaosCase(unittest.TestCase):
    """One real temp git repo per test: `repo` (an uncommitted new block finding) and `base`."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.repo, self.base = world.make_repo(self.root)

    def assert_rule_holds(self, results: list[world.Result]) -> None:
        self.assertEqual(world.all_problems(results), [])

    def assert_blocks(self, result: world.Result) -> None:
        """Exit 2 with the finding named: the strongest outcome."""
        self.assertEqual(result.code, 2, result.text)
        self.assertIn(world.FINDING_ID, result.text)

    def run_all(
        self, env: dict[str, str] | None = None, timeout: float = 120
    ) -> dict[str, world.Result]:
        return {
            "edit": world.run_edit(self.repo, env, timeout),
            "stop": world.run_stop(self.repo, env, timeout),
            "check": world.run_check(self.repo, env, timeout),
            "audit": world.run(
                ["audit", "--since", self.base], self.repo, env=env, timeout=timeout
            ),
        }
