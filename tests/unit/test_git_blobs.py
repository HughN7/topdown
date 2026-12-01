"""Batched base-blob reads never shift a reply onto the wrong path (E.18 fix round 2)."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.git_blobs import cached_blob, prefetched_blobs


class BatchReadTests(GitRepoCase):
    def _read(self, rel_paths: list[str]) -> dict[str, str | None]:
        git_root = self.root.resolve()
        with prefetched_blobs(git_root, "HEAD", rel_paths):
            return {rel: cached_blob(git_root, "HEAD", rel) for rel in rel_paths}

    def test_directory_at_head_does_not_shift_later_paths(self) -> None:
        self.write("dir.py/inner.txt", "x\n")
        self.write("d.py", "D\n")
        self.write("e.py", "E\n")
        self.commit_all()
        found = self._read(["dir.py", "d.py", "e.py"])
        self.assertEqual(found, {"dir.py": None, "d.py": "D\n", "e.py": "E\n"})

    def test_missing_path_before_a_blob_keeps_the_blob(self) -> None:
        self.write("b.py", "hi")
        self.commit_all()
        found = self._read(["a.py", "b.py", "c.py"])
        self.assertEqual(found, {"a.py": None, "b.py": "hi", "c.py": None})

    def test_newline_path_is_left_out_not_split(self) -> None:
        self.write("d.py", "D\n")
        self.write("e.py", "E\n")
        self.commit_all()
        found = self._read(["c.py\nzz", "d.py", "e.py"])
        self.assertEqual(found, {"c.py\nzz": None, "d.py": "D\n", "e.py": "E\n"})

    def test_missing_path_with_a_space_keeps_the_present_path(self) -> None:
        self.write("a", "")
        self.commit_all()
        found = self._read(["a", "b c"])
        self.assertEqual(found, {"a": "", "b c": None})


class PrefetchReplyTests(unittest.TestCase):
    def test_malformed_header_aborts_the_batch(self) -> None:
        git_root = Path("repo")
        for stdout in (b"abc blob nope\nhi\n", b"abc blob 2\nhi"):
            reply = subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout)
            with mock.patch("topdown.shell.git_blobs.subprocess.run", return_value=reply):
                with prefetched_blobs(git_root, "HEAD", ["a", "b"]):
                    found = {rel: cached_blob(git_root, "HEAD", rel) for rel in ("a", "b")}
            self.assertEqual(found, {"a": None, "b": None}, msg=repr(stdout))


if __name__ == "__main__":
    unittest.main()
