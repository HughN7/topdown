"""Stop: a failed `git` listing of the changed files prints its line, also under the loop guard."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.stop_check import run_stop_check
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
LISTING_FAILED = "Failed to list git files."


class StopChangeErrorTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)

    def _run(self, *, report_only: bool) -> tuple[int, str]:
        payload = json.dumps({"cwd": str(self.root), "stop_hook_active": report_only})
        buffer = io.StringIO()
        listing = mock.patch(
            "topdown.shell.stop_check.changed_since_base", return_value=(None, LISTING_FAILED)
        )
        with listing, contextlib.redirect_stdout(buffer):
            code = run_stop_check(payload)
        return code, buffer.getvalue()

    def test_change_error_prints_its_line(self) -> None:
        self._start()
        code, out = self._run(report_only=False)
        self.assertEqual(code, 0)
        self.assertIn(LISTING_FAILED.rstrip("."), out)

    def test_change_error_under_loop_guard_prints_its_line(self) -> None:
        self._start()
        code, out = self._run(report_only=True)
        self.assertEqual(code, 0)
        self.assertIn(LISTING_FAILED.rstrip("."), out)


if __name__ == "__main__":
    unittest.main()
