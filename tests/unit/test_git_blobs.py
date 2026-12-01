"""Batched base-blob reads never shift a reply onto the wrong path (E.18 fix round 2)."""

from __future__ import annotations

import unittest

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.git_blobs import _batch_read, _parse_batch


class ParseBatchTests(unittest.TestCase):
    def test_missing_and_blob_replies(self) -> None:
        data = b"x:a missing\nabc blob 2\nhi\nx:c missing\n"
        self.assertEqual(_parse_batch(data, "x", ["a", "b", "c"]), {"b": "hi"})

    def test_tree_reply_is_skipped_with_its_content(self) -> None:
        data = b"abc tree 4\nXXXX\ndef blob 2\nhi\n"
        self.assertEqual(_parse_batch(data, "x", ["dir.py", "d.py"]), {"d.py": "hi"})

    def test_malformed_header_aborts_the_batch(self) -> None:
        self.assertEqual(_parse_batch(b"abc blob nope\nhi\n", "x", ["a", "b"]), {})
        self.assertEqual(_parse_batch(b"abc blob 2\nhi", "x", ["a", "b"]), {})


class BatchReadTests(GitRepoCase):
    def test_directory_at_head_does_not_shift_later_paths(self) -> None:
        self.write("dir.py/inner.txt", "x\n")
        self.write("d.py", "D\n")
        self.write("e.py", "E\n")
        self.commit_all()
        found = _batch_read(self.root.resolve(), "HEAD", ["dir.py", "d.py", "e.py"])
        self.assertEqual(found, {"d.py": "D\n", "e.py": "E\n"})

    def test_newline_path_is_left_out_not_split(self) -> None:
        self.write("d.py", "D\n")
        self.write("e.py", "E\n")
        self.commit_all()
        found = _batch_read(self.root.resolve(), "HEAD", ["c.py\nzz", "d.py", "e.py"])
        self.assertEqual(found, {"d.py": "D\n", "e.py": "E\n"})

    def test_missing_path_with_a_space_keeps_the_present_path(self) -> None:
        self.write("a", "")
        self.commit_all()
        found = _batch_read(self.root.resolve(), "HEAD", ["a", "b c"])
        self.assertEqual(found, {"a": ""})
