"""A deleted trust point is found in git and blocks Stop (F5)."""

from __future__ import annotations

import shutil

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
DELETED = (
    "Topdown: .topdown/trust.toml was deleted; a human must run topdown trust "
    "to approve the current state."
)
TRUST_REF = "refs/topdown/trust"


class TrustDeletedTests(GitRepoCase):
    def _start(self, *, trust: bool = True) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        if trust:
            write_trust(self.root)

    def test_trust_is_backed_up_in_a_git_ref(self) -> None:
        self._start()
        self.assertTrue(self.git("rev-parse", "--verify", TRUST_REF))
        stored = self.git("cat-file", "-p", TRUST_REF)
        self.assertEqual(stored.strip(), (self.root / TRUST_DIR / TRUST_NAME).read_text().strip())

    def test_deleted_trust_dir_blocks_stop(self) -> None:
        self._start()
        self.write("a.py", NESTED)
        self.commit_all("bad")
        shutil.rmtree(self.root / TRUST_DIR)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(DELETED, result.stderr)
        self.assertEqual(self.stop().returncode, 2)  # not only once

    def test_deleted_trust_found_in_history_without_the_ref(self) -> None:
        self._start()
        self.commit_all("trust committed")
        self.git("update-ref", "-d", TRUST_REF)
        shutil.rmtree(self.root / TRUST_DIR)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(DELETED, result.stderr)
