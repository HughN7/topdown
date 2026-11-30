"""Shared base-ref resolver and changed-since-base helpers in `topdown/shell/git.py` (Wave 8 E.3).

Resolution order: merge-base with the remote default branch, else the trust point commit,
else HEAD with a notice. Every case here runs in a temp repo from `GitRepoCase`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.git import (
    HEAD_FALLBACK_NOTICE,
    MERGE_BASE_NOTICE,
    NO_TRUST_BLOCK,
    TRUST_MISSING_NOTICE,
    BaseRef,
    blob_text,
    changed_since_base,
    diff_hunks,
    head_blob,
    present_paths,
    probe_dir_of,
    resolve_base_ref,
)
from topdown.shell.git_refs import is_full_commit_id


class BaseRefTests(GitRepoCase):
    def _commit_a(self, text: str = "A = 1\n") -> str:
        self.write("a.py", text)
        return self.commit_all("a")

    def test_remote_merge_base(self) -> None:
        sha_a = self._commit_a()
        self.make_remote()
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        self.assertEqual(resolve_base_ref(self.root), BaseRef(sha_a, "remote", "origin/main", ""))

    def test_origin_main_without_origin_head(self) -> None:
        sha_a = self._commit_a()
        self.make_remote(set_head=False)
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        self.assertEqual(resolve_base_ref(self.root), BaseRef(sha_a, "remote", "origin/main", ""))

    def test_origin_master(self) -> None:
        sha_a = self._commit_a()
        self.make_remote(branch="master", set_head=False)
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        self.assertEqual(resolve_base_ref(self.root), BaseRef(sha_a, "remote", "origin/master", ""))

    def test_detached_head(self) -> None:
        sha_a = self._commit_a()
        self.make_remote()
        self.git("checkout", "-q", "--detach")
        base = resolve_base_ref(self.root)
        self.assertEqual(base.source, "remote")
        self.assertEqual(base.ref, sha_a)

    def test_unrelated_history_falls_back(self) -> None:
        self._commit_a()
        self.make_remote()
        self.git("checkout", "-q", "--orphan", "other")
        self.commit_all("other")
        self.assertEqual(
            resolve_base_ref(self.root),
            BaseRef("HEAD", "head", "HEAD", MERGE_BASE_NOTICE.format(remote="origin/main")),
        )

    def test_trust_commit(self) -> None:
        sha_a = self._commit_a()
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit=sha_a),
            BaseRef(sha_a, "trust", "trust point", ""),
        )

    def test_amended_trust_commit_uses_merge_base(self) -> None:
        sha_a = self._commit_a()
        self.write("a.py", "A = 2\n")
        sha_b = self.commit_all("b")
        self.git("commit", "--amend", "-q", "-m", "b2")
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit=sha_b),
            BaseRef(sha_a, "trust", "trust point", ""),
        )

    def test_pruned_trust_commit_falls_back_with_notice(self) -> None:
        self._commit_a()
        self.write("a.py", "A = 2\n")
        sha_b = self.commit_all("b")
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.git("reflog", "expire", "--expire=now", "--all")
        self.git("prune", "--expire=now")
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit=sha_b),
            BaseRef("HEAD", "head", "HEAD", TRUST_MISSING_NOTICE.format(commit=sha_b[:12])),
        )

    def test_trust_unborn_means_no_base(self) -> None:
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit=""),
            BaseRef(None, "trust", "trust point", ""),
        )

    def test_unknown_trust_commit(self) -> None:
        self._commit_a()
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit="0" * 40),
            BaseRef("HEAD", "head", "HEAD", TRUST_MISSING_NOTICE.format(commit="0" * 12)),
        )

    def test_neither(self) -> None:
        self._commit_a()
        self.assertEqual(
            resolve_base_ref(self.root),
            BaseRef("HEAD", "head", "HEAD", HEAD_FALLBACK_NOTICE, NO_TRUST_BLOCK),
        )

    def test_not_git(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        base = resolve_base_ref(plain)
        self.assertEqual(base.source, "none")
        self.assertEqual(base.ref, "HEAD")

    def test_changed_since_base_includes_unpushed_and_untracked(self) -> None:
        self._commit_a()
        self.make_remote()
        self.write("b.py", "B = 1\n")
        self.commit_all("b")
        self.write("c.py", "C = 1\n")
        changed, error = changed_since_base(self.root, resolve_base_ref(self.root))
        self.assertIsNone(error)
        self.assertEqual(
            changed,
            frozenset({(self.root / "b.py").resolve(), (self.root / "c.py").resolve()}),
        )

    def test_changed_since_no_base_lists_everything(self) -> None:
        self._commit_a()
        self.write("c.py", "C = 1\n")
        changed, error = changed_since_base(self.root, BaseRef(None, "trust"))
        self.assertIsNone(error)
        self.assertIsNotNone(changed)
        self.assertIn((self.root / "a.py").resolve(), changed)
        self.assertIn((self.root / "c.py").resolve(), changed)

    def test_head_blob_none_ref(self) -> None:
        self._commit_a()
        self.assertEqual(head_blob(self.root / "a.py", None).status, "no-head")

    def test_diff_hunks_against_ref(self) -> None:
        sha_a = self._commit_a("A = 1\nA = 2\nA = 3\n")
        self.write("a.py", "A = 1\nA = 22\nA = 3\n")
        self.commit_all("b")
        self.assertEqual(diff_hunks(self.root / "a.py", "", sha_a), ((2, 2),))
        self.assertEqual(diff_hunks(self.root / "a.py"), ())

    def test_present_paths_and_blob_text(self) -> None:
        sha_a = self._commit_a()
        self.assertEqual(
            present_paths(self.root, sha_a, ["a.py", "x/topdown.toml"]), frozenset({"a.py"})
        )
        self.assertEqual(blob_text(self.root, sha_a, "a.py"), "A = 1\n")

    def _force_push_root(self, remote: Path) -> None:
        scratch = self.tmp / "scratch"
        self.git("clone", "-q", str(remote), str(scratch), cwd=self.tmp)
        self.git("checkout", "-q", "--orphan", "rewritten", cwd=scratch)
        (scratch / "x.py").write_bytes(b"X = 1\n")
        self.git("add", "-A", cwd=scratch)
        self.git("commit", "-q", "-m", "rewritten", cwd=scratch)
        self.git("push", "-q", "--force", "origin", "HEAD:main", cwd=scratch)
        self.git("fetch", "-q", "origin")

    def _unrelated_remote(self) -> str:
        """Commit A, publish it, commit B locally, then force-push an unrelated root to main.

        HEAD (B) descends from A, but origin/main shares no history with HEAD.
        Returns A's sha, which is in HEAD's history.
        """
        sha_a = self._commit_a()
        remote = self.make_remote()
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        self._force_push_root(remote)
        return sha_a

    def test_force_pushed_remote(self) -> None:
        self._commit_a()
        self._force_push_root(self.make_remote())
        base = resolve_base_ref(self.root)
        self.assertEqual(base.source, "head")
        self.assertEqual(base.ref, "HEAD")
        self.assertEqual(base.notice, MERGE_BASE_NOTICE.format(remote="origin/main"))
        self.assertTrue(base.notice.startswith("Topdown: no common ancestor with"))

    def test_unrelated_remote_falls_back_to_trust(self) -> None:
        sha_a = self._unrelated_remote()
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit=sha_a),
            BaseRef(sha_a, "trust", "trust point", ""),
        )

    def test_unrelated_remote_with_missing_trust_falls_back_to_head(self) -> None:
        self._unrelated_remote()
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit="0" * 40),
            BaseRef("HEAD", "head", "HEAD", TRUST_MISSING_NOTICE.format(commit="0" * 12)),
        )

    def test_unrelated_remote_with_unborn_trust_means_no_base(self) -> None:
        self._unrelated_remote()
        self.assertEqual(
            resolve_base_ref(self.root, trust_commit=""),
            BaseRef(None, "trust", "trust point", ""),
        )

    def test_symbolic_trust_commit_is_not_trusted(self) -> None:
        sha_a = self._commit_a()
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        for trust in ("HEAD", "main", sha_a[:7]):
            with self.subTest(trust_commit=trust):
                self.assertEqual(
                    resolve_base_ref(self.root, trust_commit=trust),
                    BaseRef("HEAD", "head", "HEAD", TRUST_MISSING_NOTICE.format(commit=trust[:12])),
                )

    def test_full_commit_id_trust_point_is_trusted(self) -> None:
        sha_a = self._commit_a()
        self.write("a.py", "A = 2\n")
        self.commit_all("b")
        self.assertEqual(len(sha_a), 40)
        for trust in (sha_a, sha_a.upper()):
            with self.subTest(trust_commit=trust):
                self.assertEqual(
                    resolve_base_ref(self.root, trust_commit=trust),
                    BaseRef(sha_a, "trust", "trust point", ""),
                )

    def test_option_like_refs_are_refused(self) -> None:
        self._commit_a()
        self.assertIsNone(blob_text(self.root, "--format=%H", "a.py"))
        self.assertIsNone(present_paths(self.root, "--format=%H", ["a.py"]))
        changed, error = changed_since_base(self.root, BaseRef("--format=%H", "trust"))
        self.assertIsNone(changed)
        self.assertIn("Invalid git ref", error or "")


class ProbeDirTests(GitRepoCase):
    def test_deleted_file_two_levels_deep_resolves_nearest_existing_dir(self) -> None:
        self.write("README.md", "x")
        self.assertEqual(probe_dir_of(self.root / "a" / "b" / "gone.py"), self.root)
        self.assertEqual(probe_dir_of(self.root), self.root)
        self.assertEqual(probe_dir_of(self.root / "README.md"), self.root)


class FullCommitIdTests(unittest.TestCase):
    def test_only_a_full_hex_id_is_a_commit_id(self) -> None:
        for value in ("a" * 40, "A" * 40, "0" * 64, "f" * 64):
            self.assertTrue(is_full_commit_id(value), value)
        for value in (
            "",
            "HEAD",
            "main",
            "a" * 7,
            "a" * 39,
            "a" * 41,
            "a" * 63,
            "g" * 40,
            "a" * 40 + "\n",
            "-" + "a" * 39,
        ):
            self.assertFalse(is_full_commit_id(value), value)


if __name__ == "__main__":
    unittest.main()
