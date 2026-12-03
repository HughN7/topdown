"""Second killers for the verify-discovery file limits: the size cap and the symlink boundary."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from topdown.shell.verify_discovery import discover_verify_commands

HEAD = '{"scripts":{"lint":"npx knip && oxlint ."}'
THREE_MEBIBYTES = 3 * 1024 * 1024


class ConfigSizeCapTests(unittest.TestCase):
    def test_a_package_json_of_three_megabytes_is_ignored_while_a_small_one_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(HEAD + "}", encoding="utf-8")
            self.assertEqual(discover_verify_commands(root), ("npm run lint",))
            padding = "x" * THREE_MEBIBYTES
            (root / "package.json").write_text(HEAD + ',"pad":"' + padding + '"}', encoding="utf-8")
            self.assertEqual(discover_verify_commands(root), ())


class SymlinkBoundaryTests(unittest.TestCase):
    def test_a_link_into_a_sibling_folder_named_like_the_project_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / "proj"
            sibling = base / "proj-evil"
            root.mkdir()
            sibling.mkdir()
            target = sibling / "package.json"
            target.write_text(HEAD + "}", encoding="utf-8")
            (root / "package.json").symlink_to(target)
            self.assertEqual(discover_verify_commands(root), ())

    def test_a_link_to_a_file_inside_the_project_is_still_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            real = root / "scripts.json"
            real.write_text(HEAD + "}", encoding="utf-8")
            (root / "package.json").symlink_to(real)
            self.assertEqual(discover_verify_commands(root), ("npm run lint",))


if __name__ == "__main__":
    unittest.main()
