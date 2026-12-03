"""Lane 3b: the disk walk for nested topdown.toml files skips what Topdown's walks skip.

A git-ignored folder Topdown never scans (`node_modules`, `.venv`, `.claude/worktrees`) is not
walked for its topdown.toml. A nested repository or worktree is walked like any folder: its own
loosened topdown.toml is a move, whatever kind of `.git` marks it (an agent could hide one behind
an empty `.git`, a fake gitdir, or a real `git init`). A nested toml that governs scanned files is
still compared.
"""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from tests.unit.test_audit_cmd import LOOSE_CONFIG, AuditCase

IGNORE = "node_modules/\n.venv/\nwt/\nout/\n"
SEVEN_ARGS = "def many(a, b, c, d, e, f, g):\n    return a\n"
ARITY_OFF = '[rules]\n"CANON-03/arity" = "off"\n'


class NestedTomlWalkTests(AuditCase):
    def _since_with_ignore(self) -> str:
        self.write(".gitignore", IGNORE)
        return self.base()

    def _git_marker(self, kind: str, folder: Path) -> None:
        if kind == "empty_file":
            self.write(f"{folder.name}/.git", "")
        elif kind == "empty_dir":
            (folder / ".git").mkdir()
        elif kind == "fake_gitdir":
            self.write(f"{folder.name}/.git", "gitdir: /elsewhere\n")
        else:
            subprocess.run(["git", "init", "-q", str(folder)], check=True)

    def _package_hiding_a_loosening(self, kind: str) -> tuple[int, str]:
        since = self._since_with_ignore()
        self.write("pkg2/a.py", SEVEN_ARGS)
        self.write("pkg2/topdown.toml", ARITY_OFF)
        self._git_marker(kind, self.root / "pkg2")
        code, out, _ = self.audit(since)
        return code, out

    def test_root_config_loosening_is_listed_once(self) -> None:
        self.write("topdown.toml", "[thresholds]\nmax_function_lines = 40\n")
        since = self.base()
        self.write("topdown.toml", "[thresholds]\nmax_function_lines = 200\n")
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertEqual(out.count("band function_lines/*"), 1, out)

    def test_empty_git_file_does_not_hide_a_loosened_toml(self) -> None:
        code, out = self._package_hiding_a_loosening("empty_file")
        self.assertEqual(code, 2, out)
        self.assertIn("pkg2/topdown.toml", out)

    def test_empty_git_dir_does_not_hide_a_loosened_toml(self) -> None:
        code, out = self._package_hiding_a_loosening("empty_dir")
        self.assertEqual(code, 2, out)
        self.assertIn("pkg2/topdown.toml", out)

    def test_fake_gitdir_file_does_not_hide_a_loosened_toml(self) -> None:
        code, out = self._package_hiding_a_loosening("fake_gitdir")
        self.assertEqual(code, 2, out)
        self.assertIn("pkg2/topdown.toml", out)

    def test_real_git_init_does_not_hide_a_loosened_toml(self) -> None:
        code, out = self._package_hiding_a_loosening("real_repo")
        self.assertEqual(code, 2, out)
        self.assertIn("pkg2/topdown.toml", out)

    def test_skip_folders_give_no_moves(self) -> None:
        since = self._since_with_ignore()
        for rel in ("node_modules/x", ".venv/x", ".claude/worktrees/w"):
            self.write(f"{rel}/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)

    def test_nested_repository_with_its_own_toml_lists_it_as_a_move(self) -> None:
        since = self._since_with_ignore()
        self.write("wt/.git", "gitdir: /elsewhere\n")  # Why: what a linked worktree holds
        self.write("wt/topdown.toml", LOOSE_CONFIG)
        self.write("wt/deep/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("wt/topdown.toml", out)
        self.assertIn("wt/deep/topdown.toml", out)

    def test_nested_repository_dir_with_its_own_toml_lists_it_as_a_move(self) -> None:
        since = self._since_with_ignore()
        self.write("wt/.git/HEAD", "ref: refs/heads/main\n")
        self.write("wt/topdown.toml", LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("wt/topdown.toml", out)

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
