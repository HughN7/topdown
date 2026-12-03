"""README stays short and every relative link in README and guides resolves."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
README = ROOT_DIR / "README.md"
GUIDES = sorted((ROOT_DIR / "guides").glob("*.md"))
NEW_GUIDES = ("cli.md", "configuration.md", "hooks.md", "limits.md")
WORD_CAP = 1100
WORD_TARGET = 900
LINK = re.compile(r"\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*$", re.MULTILINE)
PACKAGED_FOLDERS = ("core", "languages", "zones", "guides", "skills")
LIMITS_FACTS = (
    "## The config lock is a speed bump",
    "Git-ignored source files are not checked",
    "counted as a `syntax-error` partial scope",
    "Hooks never block on a parse error",
    "`false` means only that no I/O signal was found",
    "NOT proof of purity",
    "aliased imports and helpers are missed",
    "Treat `false` as unknown",
)


def _slug(heading: str) -> str:
    text = re.sub(r"[^\w\- ]", "", heading.lower().replace("`", ""))
    return text.strip().replace(" ", "-")


def _broken_links(path: Path) -> list[str]:
    broken: list[str] = []
    for target in LINK.findall(path.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        file_part, _, anchor = target.partition("#")
        resolved = (path.parent / file_part).resolve() if file_part else path
        if not resolved.exists():
            broken.append(f"{path.name}: {target}")
            continue
        if anchor and resolved.suffix == ".md":
            slugs = {_slug(h) for h in HEADING.findall(resolved.read_text(encoding="utf-8"))}
            if anchor not in slugs:
                broken.append(f"{path.name}: {target}")
    return broken


def _escaped_guide_links(path: Path) -> list[str]:
    escaped: list[str] = []
    for target in LINK.findall(path.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        file_part = target.partition("#")[0]
        resolved = (path.parent / file_part).resolve()
        try:
            top = resolved.relative_to(ROOT_DIR).parts[0]
        except (ValueError, IndexError):
            top = ""
        if top not in PACKAGED_FOLDERS:
            escaped.append(f"{path.name}: {target}")
    return escaped


class TestReadmeBudget(unittest.TestCase):
    def test_readme_word_cap_1100_target_900(self) -> None:
        words = len(README.read_text(encoding="utf-8").split())
        self.assertLessEqual(words, WORD_CAP)
        self.assertGreater(words, 0)
        self.assertLessEqual(WORD_TARGET, WORD_CAP)

    def test_relative_links_and_anchors_resolve_in_readme_and_guides(self) -> None:
        broken = [item for path in (README, *GUIDES) for item in _broken_links(path)]
        self.assertEqual(broken, [])

    def test_quickstart_heading_kept(self) -> None:
        self.assertIn("\n## Quickstart\n", README.read_text(encoding="utf-8"))

    def test_guides_start_with_use_this_when(self) -> None:
        for name in NEW_GUIDES:
            lines = (ROOT_DIR / "guides" / name).read_text(encoding="utf-8").splitlines()
            body = [line for line in lines[1:] if line.strip()]
            self.assertTrue(body[0].startswith("Use this when "), msg=name)

    def test_guide_links_stay_in_packaged_folders(self) -> None:
        # Why: the wheel ships only these folders, and `topdown setup` copies guides into
        # references/ where a "../" link to any other folder breaks.
        escaped = [item for path in GUIDES for item in _escaped_guide_links(path)]
        self.assertEqual(escaped, [])

    def test_limits_guide_keeps_load_bearing_facts(self) -> None:
        text = (ROOT_DIR / "guides" / "limits.md").read_text(encoding="utf-8")
        for fact in LIMITS_FACTS:
            self.assertIn(fact, text)


if __name__ == "__main__":
    unittest.main()
