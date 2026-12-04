"""Shared base-ref resolver and changed-since-base helpers in `topdown/shell/git.py` (Wave 8 E.3).

Resolution order: merge-base with the remote default branch, else HEAD with a notice. Every case
here runs in a temp repo from `GitRepoCase`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.git import (
    HEAD_FALLBACK_NOTICE,
    MERGE_BASE_NOTICE,
    BaseRef,
    blob_text,
    changed_since_base,
    diff_hunks,
    head_blob,
    present_paths,
    probe_dir_of,
    resolve_base_ref,
)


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

    def test_local_only_falls_back_to_head(self) -> None:
        self._commit_a()
        self.assertEqual(
            resolve_base_ref(self.root),
            BaseRef("HEAD", "head", "HEAD", HEAD_FALLBACK_NOTICE),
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
        changed, error = changed_since_base(self.root, BaseRef(None, "head"))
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

    def test_force_pushed_remote(self) -> None:
        self._commit_a()
        self._force_push_root(self.make_remote())
        base = resolve_base_ref(self.root)
        self.assertEqual(base.source, "head")
        self.assertEqual(base.ref, "HEAD")
        self.assertEqual(base.notice, MERGE_BASE_NOTICE.format(remote="origin/main"))
        self.assertTrue(base.notice.startswith(MERGE_BASE_NOTICE.partition("{")[0]))

    def test_option_like_refs_are_refused(self) -> None:
        self._commit_a()
        self.assertIsNone(blob_text(self.root, "--format=%H", "a.py"))
        self.assertIsNone(present_paths(self.root, "--format=%H", ["a.py"]))
        changed, error = changed_since_base(self.root, BaseRef("--format=%H", "head"))
        self.assertIsNone(changed)
        self.assertIn("Invalid git ref", error or "")


class ProbeDirTests(GitRepoCase):
    def test_deleted_file_two_levels_deep_resolves_nearest_existing_dir(self) -> None:
        self.write("README.md", "x")
        self.assertEqual(probe_dir_of(self.root / "a" / "b" / "gone.py"), self.root)
        self.assertEqual(probe_dir_of(self.root), self.root)
        self.assertEqual(probe_dir_of(self.root / "README.md"), self.root)


if __name__ == "__main__":
    unittest.main()
