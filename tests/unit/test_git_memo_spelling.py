"""Git call memo: one directory under two spellings (a symlink) is asked of git once per run."""

from __future__ import annotations

import os
import subprocess
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.git import git_root_of, memoized_git_roots


class GitMemoSpellingTests(GitRepoCase):
    def test_same_directory_under_two_spellings_asks_git_once(self) -> None:
        link = self.tmp / "repo-link"
        try:
            os.symlink(self.root, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        with (
            memoized_git_roots(),
            mock.patch("topdown.shell.git.subprocess.run", wraps=subprocess.run) as spy,
        ):
            real = git_root_of(self.root)
            via_link = git_root_of(link)
        self.assertEqual(real, via_link)
        self.assertEqual(spy.call_count, 1)
