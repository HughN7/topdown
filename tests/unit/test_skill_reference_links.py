"""Every relative link in the installed topdown skill resolves among the installed skills."""

from __future__ import annotations

import posixpath
import re
import unittest

from topdown.shell.assets import SKILL_NAMES, build_skill_file_map

LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


def _installed() -> set[str]:
    paths: set[str] = set()
    for name in SKILL_NAMES:  # the smallest set any harness gets: no human-only skills
        for rel_path in build_skill_file_map(name):
            folder = f"skills/{name}/{rel_path}"
            while folder:
                paths.add(folder)
                folder = posixpath.dirname(folder)
    return paths


class SkillReferenceLinksTests(unittest.TestCase):
    def test_every_relative_link_resolves_after_setup(self) -> None:
        installed = _installed()
        broken: list[str] = []
        checked = 0
        for rel_path, text in build_skill_file_map("topdown").items():
            for target in LINK.findall(text):
                if "://" in target:
                    continue
                checked += 1
                base = posixpath.dirname(f"skills/topdown/{rel_path}")
                if posixpath.normpath(posixpath.join(base, target)) not in installed:
                    broken.append(f"{rel_path} -> {target}")
        self.assertGreater(checked, 20)
        self.assertEqual(broken, [])

    def test_links_to_files_setup_never_installs_point_at_the_repository(self) -> None:
        text = build_skill_file_map("topdown")["references/guides/cli.md"]
        self.assertIn("/blob/main/skills/topdown-audit/SKILL.md)", text)
        self.assertIn("](../../../topdown-review/SKILL.md)", text)
        self.assertIn("](limits.md)", text)


if __name__ == "__main__":
    unittest.main()
