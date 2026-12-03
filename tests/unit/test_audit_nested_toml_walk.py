"""Lane 3b: the disk walk for nested topdown.toml files skips what Topdown's walks skip.

A git-ignored folder Topdown never scans (`node_modules`, `.venv`, `.claude/worktrees`) or a nested
repository or worktree with its own topdown.toml must not report its config as a new nested move.
A nested toml that governs scanned files is still compared.
"""

from __future__ import annotations

import unittest

from tests.unit.test_audit_cmd import LOOSE_CONFIG, AuditCase

IGNORE = "node_modules/\n.venv/\nwt/\nout/\n"


class NestedTomlWalkTests(AuditCase):
    def _since_with_ignore(self) -> str:
        self.write(".gitignore", IGNORE)
        return self.base()

    def test_skip_folders_give_no_moves(self) -> None:
        since = self._since_with_ignore()
        for rel in ("node_modules/x", ".venv/x", ".claude/worktrees/w"):
            self.write(f"{rel}/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)

    def test_nested_repository_with_its_own_toml_gives_no_move(self) -> None:
        since = self._since_with_ignore()
        self.write("wt/.git", "gitdir: /elsewhere\n")  # Why: what a linked worktree holds
        self.write("wt/topdown.toml", LOOSE_CONFIG)
        self.write("wt/deep/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)

    def test_nested_repository_dir_with_its_own_toml_gives_no_move(self) -> None:
        since = self._since_with_ignore()
        self.write("wt/.git/HEAD", "ref: refs/heads/main\n")
        self.write("wt/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)

    def test_ignored_folder_that_is_scanned_still_compares_its_toml(self) -> None:
        since = self._since_with_ignore()
        self.write("out/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("out/topdown.toml", out)

    def test_nested_repository_without_its_own_toml_still_compares_a_deeper_toml(self) -> None:
        since = self._since_with_ignore()
        self.write("wt/.git", "gitdir: /elsewhere\n")
        self.write("wt/pkg/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("wt/pkg/topdown.toml", out)


if __name__ == "__main__":
    unittest.main()
