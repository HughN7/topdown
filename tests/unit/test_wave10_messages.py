"""Wave 10 messages nobody tested: each is pinned through the code path that prints it.

Where a message does not literally name its next step, the test pins what the code really
prints. The text itself is not changed here.
"""

from __future__ import annotations

import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell import stop_check
from topdown.shell.audit_cmd import run_audit
from topdown.shell.audit_scope import MTIME_LIMIT_REASON
from topdown.shell.hook import LOCK_REFUSAL, refuses_locked_edit
from topdown.shell.hook_judge import PENDING_NOTICE
from topdown.shell.stop_check import STOP_GAP
from topdown.shell.stop_outcome import StopJudgement
from topdown.shell.stop_reach import Reach
from topdown.shell.trust import write_trust

CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
BAD = (
    "# [L0] Many Arguments\n"
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)
CLEAN = (
    "# [L0] Many Arguments\ndef many(first: int, second: int) -> int:\n    return first + second\n"
)
WAIVED_BAD = (
    "# [L0] Many Arguments\n"
    '# topdown-ignore(CANON-03, reason="kept so the hook sees a waiver")\n'
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)


class MessageShapeTests(unittest.TestCase):
    def test_each_message_is_one_string_that_formats_with_its_fields(self) -> None:
        cases = (
            (LOCK_REFUSAL, {"target": "topdown.toml"}),
            (STOP_GAP, {"names": "a.py", "checkout": "/x", "why": "timeout"}),
            (PENDING_NOTICE, {"path": "a.py", "line": 2}),
            (MTIME_LIMIT_REASON, {}),
        )
        for text, fields in cases:
            with self.subTest(message=text[:30]):
                self.assertIsInstance(text, str)
                self.assertNotIn("{", text.format(**fields))

    def test_lock_refusal_names_its_cause_and_its_next_step(self) -> None:
        self.assertIn("TOPDOWN_LOCK_CONFIGS=1", LOCK_REFUSAL)
        self.assertIn("Refactor source code", LOCK_REFUSAL)
        self.assertIn("ask a human", LOCK_REFUSAL)


class MessageEmittedTests(GitRepoCase):
    def test_lock_refusal_is_printed_for_a_locked_config_edit(self) -> None:
        target = self.write("topdown.toml", CONFIG)
        err = StringIO()
        with mock.patch.dict(os.environ, {"TOPDOWN_LOCK_CONFIGS": "1"}):
            with redirect_stderr(err):
                refused = refuses_locked_edit(target, target)
        self.assertTrue(refused)
        self.assertEqual(err.getvalue(), LOCK_REFUSAL.format(target=target) + "\n")

    def test_stop_gap_is_printed_when_a_sibling_checkout_cannot_be_judged(self) -> None:
        sibling = Path("/x")
        reach = Reach(elsewhere=((sibling, frozenset({Path("a.py")})),))
        with (
            mock.patch.object(stop_check, "setup_health"),
            mock.patch("topdown.shell.stop_judge.batched_base_blobs"),
            mock.patch("topdown.shell.stop_judge.judge_changed", return_value=(None, "timeout")),
        ):
            judgement, reason = stop_check._judge_all(
                self.root,
                None,
                frozenset(),
                reach,
                start=0.0,
                report_only=True,
            )
        self.assertIsNone(reason)
        self.assertIsInstance(judgement, StopJudgement)
        self.assertIn(
            STOP_GAP.format(names="a.py", checkout=sibling, why="timeout"), judgement.notices
        )

    def test_pending_notice_is_printed_for_a_waiver_new_since_the_base(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.write("bad.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        self.write("bad.py", WAIVED_BAD)
        _, _, err = self.hook(self.root / "bad.py")
        self.assertIn(PENDING_NOTICE.format(path="bad.py", line=2), err)

    def test_mtime_limit_is_named_when_a_git_ignored_file_is_present(self) -> None:
        self.write(".gitignore", "ignored.py\n")
        self.write("topdown.toml", CONFIG)
        since = self.commit_all("base")
        self.write("ignored.py", BAD)
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            run_audit(since, self.root, True)
        report = json.loads(out.getvalue())
        reasons = [item["reason"] for item in report["not_covered"]]
        self.assertIn(MTIME_LIMIT_REASON, reasons)


if __name__ == "__main__":
    unittest.main()
