"""Wave 11 doc pins: ignored-file limit, audit checklist, read-only review, Stop base, tier tags."""

from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
README = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
HOOKS = (ROOT_DIR / "guides" / "hooks.md").read_text(encoding="utf-8")
GUIDES_TEXT = "\n".join(
    path.read_text(encoding="utf-8") for path in sorted((ROOT_DIR / "guides").glob("*.md"))
)
AUDIT = (ROOT_DIR / "skills" / "topdown-audit" / "SKILL.md").read_text(encoding="utf-8")
REVIEW = (ROOT_DIR / "skills" / "topdown-review" / "SKILL.md").read_text(encoding="utf-8")
CHECKLIST_KEYWORDS = (
    "time zone",
    "Duplicated contracts",
    "Same output",
    "output path",
    "silent fallback",
    "executed or not executed",
    "git-ignored",
)
TIER_TEXT_PATTERN = re.compile(r"\[L[1-3]\]|\bL[1-3]\b")


def _taught_texts() -> list[str]:
    paths = [ROOT_DIR / "README.md"]
    paths += sorted((ROOT_DIR / "skills").glob("**/*.md"))
    paths += sorted((ROOT_DIR / "guides").glob("*.md"))
    return [path.read_text(encoding="utf-8") for path in paths]


class TestWave11Docs(unittest.TestCase):
    def test_readme_states_ignored_file_limit(self) -> None:
        self.assertIn("git-ignored source files were not checked", README)
        self.assertIn("never blocks", README)

    def test_audit_skill_has_each_checklist_item(self) -> None:
        for keyword in CHECKLIST_KEYWORDS:
            self.assertIn(keyword.lower(), AUDIT.lower(), msg=keyword)

    def test_review_skill_stays_read_only(self) -> None:
        self.assertIn("read-only", REVIEW)
        for phrase in ("delete it", "Prune unused"):
            self.assertNotIn(phrase, REVIEW)

    def test_stop_baseline_explained_once(self) -> None:
        self.assertEqual(HOOKS.count("It never uses the turn start."), 1)
        self.assertEqual(README.count("It never uses the turn start."), 0)

    def test_readme_tier_snippet_uses_current_key(self) -> None:
        blocks = [
            block
            for block in re.findall(r"```toml\n(.*?)```", README + GUIDES_TEXT, re.DOTALL)
            if "allow_loop_index_names" in block
        ]
        self.assertEqual(len(blocks), 1)
        data = tomllib.loads(blocks[0])
        self.assertIn("allow_loop_index_names", data["thresholds"])
        self.assertNotIn("require_tier_tags", data["thresholds"])
        self.assertNotIn("require_tier_tags", data)

    def test_no_stale_count_ten(self) -> None:
        for text in (README, GUIDES_TEXT):
            self.assertNotIn("| Python | 10 |", text)
            self.assertNotIn("· 10 violations)", text)

    def test_core_base_still_50_lines(self) -> None:
        base = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(base.splitlines()), 50)

    def test_user_docs_do_not_teach_l1_to_l3_tags(self) -> None:
        for text in _taught_texts():
            self.assertEqual(TIER_TEXT_PATTERN.findall(text), [])


if __name__ == "__main__":
    unittest.main()
