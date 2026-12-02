"""Real temp-repo tests for the read-only git readers behind `topdown audit` (lane A2).

Every repo is a temp repo from GitRepoCase, so no enclosing checkout is touched. Ref writes
(`update-ref`) only ever happen inside those temp repos, to set up the state under test.
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell import audit_git
from topdown.shell.trust_ref import TRUST_REFS

FAR_FUTURE_DATE = "2099-01-01T00:00:00Z"


class ResolveSinceTests(GitRepoCase):
    def test_known_commit_resolves_to_its_full_hash(self) -> None:
        self.write("a.py", "x = 1\n")
        base = self.commit_all("base")
        resolved = audit_git.resolve_since(self.root, base[:8])
        self.assertEqual(resolved, audit_git.ResolvedSince(base, None))

    def test_unknown_commit_is_named_in_the_error(self) -> None:
        self.write("a.py", "x = 1\n")
        self.commit_all("base")
        resolved = audit_git.resolve_since(self.root, "feedface")
        self.assertEqual(resolved, audit_git.ResolvedSince(None, "unknown commit 'feedface'"))

    def test_repository_without_commits_says_nothing_to_audit(self) -> None:
        resolved = audit_git.resolve_since(self.root, "HEAD")
        self.assertEqual(
            resolved,
            audit_git.ResolvedSince(None, audit_git.NO_COMMITS_ERROR),
        )

    def test_option_like_since_is_rejected_before_git_sees_it(self) -> None:
        self.write("a.py", "x = 1\n")
        self.commit_all("base")
        resolved = audit_git.resolve_since(self.root, "--output=/tmp/nowhere")
        self.assertIsNone(resolved.commit)
        self.assertIn("option", resolved.error or "")

    def test_directory_outside_a_repository_is_not_a_repo(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        resolved = audit_git.resolve_since(plain, "HEAD")
        self.assertEqual(resolved, audit_git.ResolvedSince(None, "not inside a git repository"))

    def test_shallow_clone_missing_commit_mentions_shallow(self) -> None:
        self.write("a.py", "x = 1\n")
        first = self.commit_all("first")
        self.write("a.py", "x = 2\n")
        self.commit_all("second")
        shallow = self.tmp / "shallow"
        self.git("clone", "-q", "--depth", "1", f"file://{self.root}", str(shallow), cwd=self.tmp)
        resolved = audit_git.resolve_since(shallow, first)
        self.assertIsNone(resolved.commit)
        self.assertIn(f"unknown commit '{first}'", resolved.error or "")
        self.assertIn("shallow", resolved.error or "")


class AuditFileSetTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("tracked.py", "x = 1\n")
        self.write("old.py", "gone = True\n")
        self.write("sp ace.py", "space = 1\n")
        self.since = self.commit_all("base")

    def test_changed_covers_committed_staged_and_unstaged(self) -> None:
        self.write("later.py", "later = 1\n")
        self.commit_all("later")
        self.write("tracked.py", "x = 2\n")
        self.write("staged.py", "staged = 1\n")
        self.git("add", "staged.py")
        files = audit_git.audit_file_set(self.root, self.since)
        self.assertEqual(set(files.changed), {"later.py", "tracked.py", "staged.py"})

    def test_deleted_files_are_not_changed(self) -> None:
        (self.root / "old.py").unlink()
        self.git("rm", "-q", "sp ace.py")
        files = audit_git.audit_file_set(self.root, self.since)
        self.assertEqual(files.changed, ())

    def test_untracked_files_are_listed_and_not_changed(self) -> None:
        self.write("fresh.py", "fresh = 1\n")
        files = audit_git.audit_file_set(self.root, self.since)
        self.assertEqual(files.untracked, ("fresh.py",))
        self.assertEqual(files.changed, ())

    def test_odd_filenames_come_back_exactly(self) -> None:
        self.write("naïve name.py", "a = 1\n")
        self.write('quo"te.py', "b = 1\n")
        self.write("sp ace.py", "space = 2\n")
        files = audit_git.audit_file_set(self.root, self.since)
        self.assertEqual(set(files.untracked), {"naïve name.py", 'quo"te.py'})
        self.assertEqual(files.changed, ("sp ace.py",))

    def test_ignored_files_drop_topdown_skip_directories(self) -> None:
        self.write(".gitignore", "*.log\nnode_modules/\nvendor/\n")
        self.commit_all("ignore rules")
        self.write("debug.log", "noise\n")
        self.write("node_modules/pkg/index.js", "module.exports = 1\n")
        self.write("vendor/lib.py", "lib = 1\n")
        files = audit_git.audit_file_set(self.root, self.since)
        self.assertEqual(set(files.ignored), {"debug.log", "vendor/lib.py"})

    def test_nested_repository_files_are_listed_and_its_dir_is_not_untracked(self) -> None:
        self.write("nested/inner.py", "inner = 1\n")
        self.write("nested/deep/ok.py", "ok = 1\n")
        self.write("nested/node_modules/x.js", "x = 1\n")
        self.git("init", "-q", "nested")
        files = audit_git.audit_file_set(self.root, self.since)
        self.assertEqual(files.nested, ("nested/deep/ok.py", "nested/inner.py"))
        self.assertFalse(any(path.startswith("nested") for path in files.untracked))

    def test_listing_failure_is_reported_not_silent(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        files = audit_git.audit_file_set(plain, "HEAD")
        self.assertEqual(files.changed, ())
        self.assertEqual(files.untracked, ())
        self.assertEqual(len(files.unreadable), 3)
        self.assertTrue(all("failed" in reason for reason in files.unreadable))

    def test_option_like_since_is_unreadable_not_passed_to_git(self) -> None:
        files = audit_git.audit_file_set(self.root, "--output=/tmp/nowhere")
        self.assertEqual(files.changed, ())
        self.assertEqual(len(files.unreadable), 1)


class SinceBlobTests(GitRepoCase):
    def test_text_at_since_is_kept_after_an_edit(self) -> None:
        self.write("tracked.py", "old = 1\n")
        since = self.commit_all("base")
        self.write("tracked.py", "new = 1\n")
        self.commit_all("edit")
        self.assertEqual(audit_git.since_blob(self.root, since, "tracked.py"), "old = 1\n")

    def test_file_absent_at_since_is_none(self) -> None:
        self.write("tracked.py", "old = 1\n")
        since = self.commit_all("base")
        self.assertIsNone(audit_git.since_blob(self.root, since, "missing.py"))

    def test_odd_filename_is_read(self) -> None:
        self.write("naïve name.py", "odd = 1\n")
        since = self.commit_all("base")
        self.assertEqual(audit_git.since_blob(self.root, since, "naïve name.py"), "odd = 1\n")

    def test_option_like_since_is_none(self) -> None:
        self.write("tracked.py", "old = 1\n")
        self.commit_all("base")
        self.assertIsNone(audit_git.since_blob(self.root, "--output=x", "tracked.py"))


class RemoteRefMovesTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("a.py", "a = 1\n")
        self.base = self.commit_all("base")
        self.make_remote()

    def move_remote_tracking_to_new_commit(self, message: str) -> str:
        self.write(f"{message}.py", "x = 1\n")
        new = self.commit_all(message)
        self.git("update-ref", "refs/remotes/origin/main", new)
        return new

    def test_update_ref_on_remote_tracking_ref_is_a_move(self) -> None:
        second = self.move_remote_tracking_to_new_commit("second")
        moves = audit_git.remote_ref_moves(self.root, self.base)
        update = [move for move in moves if move.new == second]
        self.assertEqual(len(update), 1)
        self.assertEqual(update[0].ref, "refs/remotes/origin/main")
        self.assertEqual(update[0].old, self.base)

    def test_fetch_entries_are_listed_unclassified(self) -> None:
        # Why: whether a bare `fetch` writes a reflog entry depends on the git version, so push
        # from a second clone and fetch the new commit: that always moves refs/remotes/origin/main.
        other = self.tmp / "other"
        self.git(
            "clone", "-q", "-b", "main", str(self.tmp / "remote.git"), str(other), cwd=self.tmp
        )
        (other / "pushed.py").write_text("pushed = 1\n", encoding="utf-8")
        self.git("add", "-A", cwd=other)
        self.git(
            "-c",
            "user.name=other",
            "-c",
            "user.email=o@example.com",
            "commit",
            "-q",
            "-m",
            "p",
            cwd=other,
        )
        self.git("push", "-q", "origin", "HEAD:main", cwd=other)
        self.git("fetch", "-q", "origin")
        moves = audit_git.remote_ref_moves(self.root, self.base)
        fetched = [move for move in moves if move.ref == "refs/remotes/origin/main"]
        self.assertTrue(any(move.reason.startswith("fetch") for move in fetched))

    def test_each_old_value_is_the_previous_entry(self) -> None:
        second = self.move_remote_tracking_to_new_commit("second")
        third = self.move_remote_tracking_to_new_commit("third")
        moves = {move.new: move for move in audit_git.remote_ref_moves(self.root, self.base)}
        self.assertEqual(moves[third].old, second)
        self.assertEqual(moves[second].old, self.base)

    def test_entries_older_than_since_are_left_out(self) -> None:
        self.move_remote_tracking_to_new_commit("second")
        self.write("future.py", "future = 1\n")
        with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": FAR_FUTURE_DATE}):
            future = self.commit_all("future")
        self.assertEqual(audit_git.remote_ref_moves(self.root, future), [])


class NoRemoteTests(GitRepoCase):
    def test_repository_without_remote_refs_has_no_remote_moves(self) -> None:
        self.write("a.py", "a = 1\n")
        base = self.commit_all("base")
        self.assertEqual(audit_git.remote_ref_moves(self.root, base), [])
        self.assertEqual(audit_git.trust_ref_moves(self.root, base), [])


class TrustRefMovesTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("a.py", "a = 1\n")
        self.base = self.commit_all("base")
        self.ref = f"{TRUST_REFS}/abc123"

    def blob(self, text: str) -> str:
        path = self.write("scratch.toml", text)
        return self.git("hash-object", "-w", str(path))

    def test_default_config_writes_no_reflog_for_trust_refs(self) -> None:
        self.git("config", "core.logAllRefUpdates", "true")
        self.git("update-ref", self.ref, self.blob("one = 1\n"))
        self.assertEqual(audit_git.trust_ref_moves(self.root, self.base), [])

    def test_logall_always_reflog_is_read_for_blob_valued_trust_refs(self) -> None:
        self.git("config", "core.logAllRefUpdates", "always")
        first = self.blob("one = 1\n")
        second = self.blob("two = 2\n")
        self.git("update-ref", self.ref, first)
        self.git("update-ref", self.ref, second)
        moves = audit_git.trust_ref_moves(self.root, self.base)
        update = [move for move in moves if move.new == second]
        self.assertEqual(len(update), 1)
        self.assertEqual(update[0].ref, self.ref)
        self.assertEqual(update[0].old, first)


class UnloggedRefsTests(GitRepoCase):
    """Refs that exist but have no reflog file. Both logging settings are set explicitly, so the
    result does not depend on git's defaults or on what a clone or fetch happens to write."""

    def setUp(self) -> None:
        super().setUp()
        self.write("a.py", "a = 1\n")
        self.base = self.commit_all("base")

    def test_remote_ref_made_with_logging_off_is_listed(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", "refs/remotes/origin/feature", self.base)
        self.assertEqual(
            audit_git.remote_refs_without_reflog(self.root), ["refs/remotes/origin/feature"]
        )

    def test_remote_ref_git_logged_is_not_listed(self) -> None:
        self.git("config", "core.logAllRefUpdates", "true")
        self.git("update-ref", "refs/remotes/origin/feature", self.base)
        self.assertEqual(audit_git.remote_refs_without_reflog(self.root), [])

    def test_only_the_unlogged_remote_refs_are_listed(self) -> None:
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("update-ref", "refs/remotes/origin/quiet", self.base)
        self.git("config", "core.logAllRefUpdates", "true")
        self.git("update-ref", "refs/remotes/origin/logged", self.base)
        self.assertEqual(
            audit_git.remote_refs_without_reflog(self.root), ["refs/remotes/origin/quiet"]
        )

    def test_trust_ref_with_default_logging_is_listed(self) -> None:
        self.git("config", "core.logAllRefUpdates", "true")
        self.git("update-ref", f"{TRUST_REFS}/abc123", self.base)
        self.assertEqual(audit_git.trust_refs_without_reflog(self.root), [f"{TRUST_REFS}/abc123"])

    def test_trust_ref_with_logging_always_is_not_listed(self) -> None:
        self.git("config", "core.logAllRefUpdates", "always")
        self.git("update-ref", f"{TRUST_REFS}/abc123", self.base)
        self.assertEqual(audit_git.trust_refs_without_reflog(self.root), [])

    def test_repository_without_these_refs_lists_nothing(self) -> None:
        self.assertEqual(audit_git.remote_refs_without_reflog(self.root), [])
        self.assertEqual(audit_git.trust_refs_without_reflog(self.root), [])


if __name__ == "__main__":
    unittest.main()
