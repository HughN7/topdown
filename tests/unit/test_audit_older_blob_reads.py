"""Older-commit topdown.toml reads: a blob git cannot give is a 'could not read' gap, never 'clean'.

An absent file is a fact (defaults apply), so it is not a gap. An unparsable file is read as no
config, the same as the newest-commit window reads it, so it is not a gap either.
"""

from __future__ import annotations

import os
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.models import COULD_NOT_READ, NotCovered
from topdown.shell import audit_moves_run
from topdown.shell.audit_cmd import run_audit
from topdown.shell.audit_git import AuditReadError
from topdown.shell.git_deadline import clear_git_stall

REAL_RUN = subprocess.run
CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
LOOSE_CONFIG = '[rules]\n"CANON-03/arity" = "warn"\n'
GARBAGE_CONFIG = "[rules\n"
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)
SHORT = 7


class OlderBlobBase(GitRepoCase):
    """Isolated HOME and git config, a window of one commit, so the older pre-screen runs."""

    def setUp(self) -> None:
        super().setUp()
        isolated = mock.patch.dict(
            os.environ,
            {"HOME": str(self.tmp), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        )
        isolated.start()
        self.addCleanup(isolated.stop)
        window = mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 1)
        window.start()
        self.addCleanup(window.stop)
        self.addCleanup(clear_git_stall)

    def build(self, base_text: str | None, older_text: str) -> None:
        """base (since) -> older (writes `older_text`) -> newest (the window, back to CONFIG).

        The newest commit restores CONFIG so the working tree adds no config move of its own."""
        if base_text is not None:
            self.write("topdown.toml", base_text)
        self.write("bad.py", CLEAN)
        self.since = self.commit_all("base")
        self.write("topdown.toml", older_text)
        self.older = self.commit_all("older")
        self.write("topdown.toml", CONFIG)
        self.write("note.py", CLEAN)
        self.commit_all("newest")

    def drop_blob(self, rev: str) -> None:
        """Delete the loose object of `rev:topdown.toml`, as a missing object would look."""
        oid = self.git("rev-parse", f"{rev}:topdown.toml")
        loose = self.root / ".git" / "objects" / oid[:2] / oid[2:]
        self.assertTrue(loose.is_file(), "the blob must be loose for the simulation")
        loose.unlink()

    def pre_screen(self) -> tuple[list[tuple[str, str, bool]], list[NotCovered]]:
        gaps: list[NotCovered] = []
        pairs = audit_moves_run._commits_to_judge(self.root, self.since, gaps)
        return pairs, [gap for gap in gaps if gap.reason.startswith(COULD_NOT_READ)]


class MissingObjectTests(OlderBlobBase):
    def test_missing_older_blob_is_a_read_gap_not_a_clean_pass(self) -> None:
        self.build(CONFIG, LOOSE_CONFIG)
        self.drop_blob(self.older)
        pairs, reads = self.pre_screen()
        self.assertEqual([gap.path for gap in reads], [self.older[:SHORT]])
        self.assertNotIn(self.older, {rev for _, rev, _ in pairs})

    def test_missing_parent_blob_is_a_read_gap_naming_the_parent(self) -> None:
        self.build(CONFIG, LOOSE_CONFIG)
        self.drop_blob(self.since)
        _, reads = self.pre_screen()
        self.assertEqual([gap.path for gap in reads], [self.older[:SHORT]])
        self.assertIn(self.since[:SHORT], reads[0].reason)

    def test_missing_older_blob_exits_2_with_the_gap_named(self) -> None:
        self.build(CONFIG, LOOSE_CONFIG)
        self.drop_blob(self.older)
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            code = run_audit(self.since, self.root, True)
        self.assertEqual(code, 2)
        self.assertIn(COULD_NOT_READ, out.getvalue())

    def test_missing_blob_at_a_window_commit_raises_a_read_error(self) -> None:
        self.build(CONFIG, LOOSE_CONFIG)
        self.drop_blob(self.older)
        with self.assertRaises(AuditReadError):
            audit_moves_run._commit_side(self.root, self.older)


class FailingGitCallTests(OlderBlobBase):
    def setUp(self) -> None:
        super().setUp()
        self.build(CONFIG, LOOSE_CONFIG)

    def test_git_exit_128_on_an_older_commit_is_a_read_gap(self) -> None:
        with mock.patch("topdown.shell.git.subprocess.run", side_effect=self.failing):
            _, reads = self.pre_screen()
        self.assertEqual([gap.path for gap in reads], [self.older[:SHORT]])

    def test_git_timeout_on_an_older_commit_is_a_read_gap(self) -> None:
        with mock.patch("topdown.shell.git.subprocess.run", side_effect=self.timing_out):
            _, reads = self.pre_screen()
        self.assertEqual([gap.path for gap in reads], [self.older[:SHORT]])

    def failing(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if self.mentions_older(args):
            return subprocess.CompletedProcess(args, 128, b"", b"fatal: simulated")
        return REAL_RUN(args, **kwargs)  # type: ignore[call-overload]

    def timing_out(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if self.mentions_older(args):
            raise subprocess.TimeoutExpired(args, 1)
        return REAL_RUN(args, **kwargs)  # type: ignore[call-overload]

    def mentions_older(self, args: list[str]) -> bool:
        return any(str(part).startswith(self.older) for part in args)


class AbsentAndUnparsableTests(OlderBlobBase):
    def test_file_absent_at_the_parent_is_not_a_read_gap(self) -> None:
        self.build(None, LOOSE_CONFIG)
        _, reads = self.pre_screen()
        self.assertEqual(reads, [])

    def test_unparsable_file_is_read_as_no_config_like_the_window(self) -> None:
        self.build(CONFIG, GARBAGE_CONFIG)
        pairs, reads = self.pre_screen()
        self.assertEqual(reads, [])
        # Why: the window reads an unparsable file as no config (a deletion against the parent),
        # so the older pre-screen judges the same commit the same way.
        self.assertIn(self.older, {rev for _, rev, _ in pairs})
