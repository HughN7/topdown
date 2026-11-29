"""HEAD blob and working-copy diff hunk helpers in `topdown/shell/git.py` (Task 1.1)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.shell import git as git_module
from topdown.shell.git import diff_hunks, head_blob

FIVE_LINES = "one\ntwo\nthree\nfour\nfive\n"


class TestHeadBlob(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.repo = Path(temp_dir.name)
        # Temp dirs must never resolve to an enclosing repo.
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args],
            cwd=str(self.repo),
            check=True,
            capture_output=True,
        )

    def _write(self, rel_name: str, content: str) -> Path:
        path = self.repo / rel_name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        return path

    def _init_with_commit(self, rel_name: str, content: str) -> Path:
        self._git("init")
        path = self._write(rel_name, content)
        self._git("add", rel_name)
        self._git("commit", "-m", "init")
        return path

    def test_tracked_returns_head_text(self) -> None:
        path = self._init_with_commit("mod.py", FIVE_LINES)
        path.write_bytes(b"edited working copy\n")
        blob = head_blob(path)
        self.assertEqual(blob.status, "tracked")
        self.assertEqual(blob.text, FIVE_LINES)

    def test_tracked_in_subdirectory_returns_head_text(self) -> None:
        path = self._init_with_commit("pkg/inner.py", "inner = 1\n")
        self.assertEqual(head_blob(path).status, "tracked")
        self.assertEqual(head_blob(path).text, "inner = 1\n")

    def test_untracked_status(self) -> None:
        self._init_with_commit("base.txt", "base\n")
        path = self._write("new.py", "print('new')\n")
        blob = head_blob(path)
        self.assertEqual(blob.status, "untracked")
        self.assertEqual(blob.text, "")

    def test_no_head_status(self) -> None:
        self._git("init")
        path = self._write("first.py", "x = 1\n")
        self.assertEqual(head_blob(path).status, "no-head")

    def test_not_git_status(self) -> None:
        path = self._write("loose.py", "x = 1\n")
        self.assertEqual(head_blob(path).status, "not-git")

    def test_diff_hunks_changed_lines(self) -> None:
        path = self._init_with_commit("five.txt", FIVE_LINES)
        path.write_bytes("one\ntwo\nCHANGED\nfour\nfive\n".encode("utf-8"))
        self.assertEqual(diff_hunks(path), ((3, 3),))

    def test_diff_hunks_pure_deletion_anchors_at_deletion_point(self) -> None:
        path = self._init_with_commit("five.txt", FIVE_LINES)
        path.write_bytes("one\ntwo\nfour\nfive\n".encode("utf-8"))
        self.assertEqual(diff_hunks(path), ((2, 2),))
        path.write_bytes("two\nthree\nfour\nfive\n".encode("utf-8"))
        self.assertEqual(diff_hunks(path), ((1, 1),))

    def test_diff_hunks_outside_git_is_empty(self) -> None:
        path = self._write("loose.txt", "a\n")
        self.assertEqual(diff_hunks(path), ())

    def test_git_mv_keeps_head_blob_via_rename_detection(self) -> None:
        old_path = self._init_with_commit("old.py", FIVE_LINES)
        self._git("mv", "old.py", "sub_new.py")
        new_path = self.repo / "sub_new.py"
        new_path.write_bytes((FIVE_LINES + "six\n").encode("utf-8"))
        blob = head_blob(new_path)
        self.assertFalse(old_path.exists())
        self.assertEqual(blob.status, "tracked")
        self.assertEqual(blob.text, FIVE_LINES)
        self.assertEqual(blob.rename_from, "old.py")

    def test_renamed_file_diff_hunks_use_the_head_path(self) -> None:
        self._init_with_commit("old.py", FIVE_LINES)
        self._git("mv", "old.py", "moved.py")
        moved = self.repo / "moved.py"
        moved.write_bytes("one\ntwo\nCHANGED\nfour\nfive\n".encode("utf-8"))
        blob = head_blob(moved)
        self.assertEqual(diff_hunks(moved, blob.rename_from), ((3, 3),))

    def test_new_file_that_is_not_a_rename_stays_untracked(self) -> None:
        self._init_with_commit("keep.py", FIVE_LINES)
        fresh = self._write("fresh.py", "completely different\ncontent\n")
        self._git("add", "fresh.py")
        self.assertEqual(head_blob(fresh).status, "untracked")

    def test_git_show_failure_is_error_not_untracked(self) -> None:
        path = self._init_with_commit("mod.py", FIVE_LINES)
        real_run = git_module._run_git

        def failing_show(cwd_dir: Path, git_args: tuple[str, ...]) -> tuple[bytes | None, int]:
            if git_args[0] == "show":
                return None, 1
            return real_run(cwd_dir, git_args)

        with mock.patch.object(git_module, "_run_git", failing_show):
            self.assertEqual(head_blob(path).status, "error")

    def test_git_listing_failure_is_error_not_untracked(self) -> None:
        path = self._init_with_commit("mod.py", FIVE_LINES)
        real_run = git_module._run_git

        def failing_listing(cwd_dir: Path, git_args: tuple[str, ...]) -> tuple[bytes | None, int]:
            if git_args[0] == "ls-tree":
                return b"", 128
            return real_run(cwd_dir, git_args)

        with mock.patch.object(git_module, "_run_git", failing_listing):
            self.assertEqual(head_blob(path).status, "error")
