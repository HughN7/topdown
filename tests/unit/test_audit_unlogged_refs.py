"""`topdown audit` names the remote and trust refs it has no reflog for, once per namespace.

A ref with no reflog file yields no move, so without a named line the audit would read as clean.
A missing reflog is a stated limit, not a read error: it is named but does not fail the audit,
because a fresh clone has no reflog for remote branches nobody has moved since the clone. The
reflog entries a clone writes for the refs it creates are normal, so they are not moves.
"""

from __future__ import annotations

import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.models import COULD_NOT_READ, AuditReport, NotCovered, audit_exit_code
from topdown.core.audit.moves import UNLOGGED_GAP, UNLOGGED_HEAD, UNLOGGED_MORE
from topdown.shell.audit_cmd import build_report
from topdown.shell.audit_git import AuditReadError
from topdown.shell.trust import run_trust
from topdown.shell.trust_ref import TRUST_REFS

UNLOGGED_START = UNLOGGED_HEAD.partition("{")[0]
REMOTE_WHY = "git logs a remote branch only once a fetch moves it"
TRUST_WHY = "git does not log refs/topdown/ by default; the trust file diff is the other check"


def unlogged_entries(report: AuditReport) -> list[NotCovered]:
    return [item for item in report.not_covered if item.reason.startswith(UNLOGGED_START)]


class UnloggedRemoteRefTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("a.py", "a = 1\n")
        self.base = self.commit_all("base")

    def test_remote_refs_without_a_reflog_are_one_entry(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", "refs/remotes/origin/feature", self.base)
        self.git("update-ref", "refs/remotes/origin/other", self.base)
        report = build_report(self.root, self.base)
        self.assertEqual(
            unlogged_entries(report),
            [
                NotCovered(
                    "refs/remotes",
                    UNLOGGED_GAP.format(
                        head=UNLOGGED_HEAD.format(count=2, noun="remote ref", plural="s"),
                        why=REMOTE_WHY,
                        listed="origin/feature, origin/other",
                    ),
                )
            ],
        )

    def test_more_than_five_remote_refs_name_five_and_count_the_rest(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        for number in range(1, 8):
            self.git("update-ref", f"refs/remotes/origin/r{number}", self.base)
        report = build_report(self.root, self.base)
        [entry] = unlogged_entries(report)
        self.assertTrue(
            entry.reason.endswith(
                "origin/r1, origin/r2, origin/r3, origin/r4, origin/r5"
                + UNLOGGED_MORE.format(extra=2)
            ),
            entry.reason,
        )

    def test_a_remote_ref_git_logged_is_not_named(self) -> None:
        self.git("config", "core.logAllRefUpdates", "true")
        self.git("update-ref", "refs/remotes/origin/feature", self.base)
        report = build_report(self.root, self.base)
        self.assertEqual(unlogged_entries(report), [])

    def test_remote_ref_without_a_reflog_does_not_fail_the_audit(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", "refs/remotes/origin/feature", self.base)
        report = build_report(self.root, self.base)
        self.assertFalse(unlogged_entries(report)[0].reason.startswith(COULD_NOT_READ))
        self.assertEqual(report.moves, ())
        self.assertEqual(audit_exit_code(report), 0)

    def test_failed_reflog_check_is_named_once_and_fails_the_audit(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", "refs/remotes/origin/feature", self.base)
        failure = AuditReadError("reflogs are read only for git's files ref storage")
        with mock.patch("topdown.shell.audit_git._require_files_backend", side_effect=failure):
            report = build_report(self.root, self.base)
        unread = [item for item in report.not_covered if item.reason.startswith(COULD_NOT_READ)]
        self.assertEqual([item.path for item in unread], ["refs/remotes"])
        self.assertEqual(unlogged_entries(report), [])
        self.assertEqual(audit_exit_code(report), 2)


class UnloggedTrustRefTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("topdown.toml", '[rules]\n"CANON-03/arity" = "block"\n')
        self.write("a.py", "a = 1\n")
        self.commit_all("base")

    def test_trust_ref_without_a_reflog_is_one_entry_and_does_not_fail(self) -> None:
        # Why: a real trust point, made the way `topdown trust` makes it. With the default config
        # git writes no reflog for refs/topdown/, so this is the normal state, not a fault.
        with redirect_stdout(StringIO()):
            self.assertEqual(run_trust(self.root), 0)
        since = self.commit_all("trust point")
        report = build_report(self.root, since)
        [trust_ref] = self.git("for-each-ref", "--format=%(refname)", TRUST_REFS).split()
        digest = trust_ref[len(TRUST_REFS) + 1 :]
        self.assertEqual(
            unlogged_entries(report),
            [
                NotCovered(
                    TRUST_REFS,
                    UNLOGGED_GAP.format(
                        head=UNLOGGED_HEAD.format(count=1, noun="trust ref", plural=""),
                        why=TRUST_WHY,
                        listed=digest,
                    ),
                )
            ],
        )
        self.assertEqual(audit_exit_code(report), 0)


class CloneCreatedRefTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("a.py", "a = 1\n")
        self.base = self.commit_all("base")
        self.make_remote()
        self.clone = self.tmp / "clone"
        self.git(
            "clone", "-q", "-b", "main", str(self.tmp / "remote.git"), str(self.clone), cwd=self.tmp
        )

    def test_the_refs_a_clone_creates_are_not_moves(self) -> None:
        # Why: `git clone` writes a reflog entry ("clone: from ...") for refs/remotes/origin/HEAD,
        # which it creates after the audited commit. That creation is normal, not a hand move.
        report = build_report(self.clone, self.base)
        remote_moves = [move for move in report.moves if move.subject.startswith("refs/remotes/")]
        self.assertEqual(remote_moves, [])
        self.assertEqual(audit_exit_code(report), 0)

    def test_a_hand_made_update_in_a_clone_is_still_a_move(self) -> None:
        (self.clone / "b.py").write_text("b = 1\n", encoding="utf-8")
        self.git("add", "-A", cwd=self.clone)
        self.git("commit", "-q", "-m", "two", cwd=self.clone)
        new = self.git("rev-parse", "HEAD", cwd=self.clone)
        self.git("update-ref", "refs/remotes/origin/main", new, cwd=self.clone)
        report = build_report(self.clone, self.base)
        moved = [(move.kind, move.subject) for move in report.moves]
        self.assertIn(("ref_moved", "refs/remotes/origin/main"), moved)
        self.assertEqual(audit_exit_code(report), 2)


if __name__ == "__main__":
    unittest.main()
