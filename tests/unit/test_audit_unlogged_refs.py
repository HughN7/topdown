"""`topdown audit` names every remote-tracking or trust ref it has no reflog for.

A ref with no reflog file yields no move, so without a named line the audit would read as clean.
A missing reflog is a stated limit, not a read error: it is named but does not fail the audit,
because a fresh clone has no reflog for remote branches nobody has moved since the clone.
"""

from __future__ import annotations

import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.models import COULD_NOT_READ, AuditReport, audit_exit_code
from topdown.shell.audit_cmd import build_report
from topdown.shell.audit_git import AuditReadError
from topdown.shell.audit_moves_run import UNLOGGED_REMOTE_REASON, UNLOGGED_TRUST_REASON
from topdown.shell.trust import run_trust
from topdown.shell.trust_ref import TRUST_REFS

REMOTE_PATH = "refs/remotes/origin/feature"


class UnloggedRemoteRefTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("a.py", "a = 1\n")
        self.base = self.commit_all("base")

    def named(self, report: AuditReport, reason: str) -> list[str]:
        return [item.path for item in report.not_covered if item.reason == reason]

    def test_remote_ref_without_a_reflog_is_named_once(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", REMOTE_PATH, self.base)
        report = build_report(self.root, self.base)
        self.assertEqual(self.named(report, UNLOGGED_REMOTE_REASON), [REMOTE_PATH])

    def test_remote_ref_without_a_reflog_does_not_fail_the_audit(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", REMOTE_PATH, self.base)
        report = build_report(self.root, self.base)
        self.assertFalse(UNLOGGED_REMOTE_REASON.startswith(COULD_NOT_READ))
        self.assertEqual(report.moves, ())
        self.assertEqual(audit_exit_code(report), 0)

    def test_remote_ref_git_logged_is_not_named(self) -> None:
        self.git("config", "core.logAllRefUpdates", "true")
        self.git("update-ref", REMOTE_PATH, self.base)
        report = build_report(self.root, self.base)
        self.assertEqual(self.named(report, UNLOGGED_REMOTE_REASON), [])

    def test_failed_reflog_check_is_named_once_and_fails_the_audit(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", REMOTE_PATH, self.base)
        failure = AuditReadError("reflogs are read only for git's files ref storage")
        with mock.patch("topdown.shell.audit_git._require_files_backend", side_effect=failure):
            report = build_report(self.root, self.base)
        unread = [item for item in report.not_covered if item.reason.startswith(COULD_NOT_READ)]
        self.assertEqual([item.path for item in unread], ["refs/remotes"])
        self.assertEqual(self.named(report, UNLOGGED_REMOTE_REASON), [])
        self.assertEqual(audit_exit_code(report), 2)


class UnloggedTrustRefTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("topdown.toml", '[rules]\n"CANON-03/arity" = "block"\n')
        self.write("a.py", "a = 1\n")
        self.commit_all("base")

    def test_trust_ref_without_a_reflog_is_named_once_and_does_not_fail(self) -> None:
        # Why: a real trust point, made the way `topdown trust` makes it. With the default config
        # git writes no reflog for refs/topdown/, so this is the normal state, not a fault.
        with redirect_stdout(StringIO()):
            self.assertEqual(run_trust(self.root), 0)
        since = self.commit_all("trust point")
        report = build_report(self.root, since)
        trust_refs = self.git("for-each-ref", "--format=%(refname)", TRUST_REFS).split()
        self.assertEqual(len(trust_refs), 1)
        named = [item.path for item in report.not_covered if item.reason == UNLOGGED_TRUST_REASON]
        self.assertEqual(named, trust_refs)
        self.assertEqual(audit_exit_code(report), 0)


if __name__ == "__main__":
    unittest.main()
