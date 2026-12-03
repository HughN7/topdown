"""Stop: a parse error never blocks (guides/hooks.md: "A parse error never blocks the edit hook
or the stop hook"); the non-blocking "could not fully check" line names the file and the line."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.report.diff_findings import HookVerdict
from topdown.shell.stop_check import run_stop_check
from topdown.shell.stop_outcome import StopJudgement
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
BROKEN = "def f(a: int) -> int:\n    return (a +\n"
PARTIAL = "could not fully check a.py: parse error at line"


class StopParseErrorTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)

    def test_introduced_syntax_error_exits_zero_with_partial_line(self) -> None:
        self._start()
        self.write("a.py", BROKEN)
        result = self.stop()
        self.assertEqual(result.returncode, 0)
        self.assertIn(PARTIAL, json.loads(result.stdout)["systemMessage"])

    def test_verdict_flagged_syntax_blocked_does_not_block_stop(self) -> None:
        self._start()
        self.write("a.py", BROKEN)
        verdict = HookVerdict((), (), (), syntax_blocked=True)
        judgement = StopJudgement(verdict, (), "", 1)
        buffer = io.StringIO()
        judged = mock.patch(
            "topdown.shell.stop_judge.judge_changed", return_value=(judgement, None)
        )
        payload = json.dumps({"cwd": str(self.root)})
        with judged, contextlib.redirect_stdout(buffer):
            code = run_stop_check(payload)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
