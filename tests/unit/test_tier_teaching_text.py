"""Shipped agent text teaches only the optional [entry] tag, never [L1]-[L3] ranges."""

import re
import unittest
from pathlib import Path

from topdown.shell.managed_docs import build_agents_managed_block

ROOT_DIR = Path(__file__).resolve().parents[2]
RANGE_TOKEN = re.compile(r"\bL[1-3]\b|\[L[1-3]\]")
SHIPPED_DOCS = (
    ROOT_DIR / "core" / "base.md",
    ROOT_DIR / "core" / "digest.md",
    *sorted((ROOT_DIR / "languages").glob("*.md")),
    *sorted((ROOT_DIR / "zones").glob("*.md")),
)


class TestTierTeachingText(unittest.TestCase):
    def test_shipped_docs_do_not_teach_l1_to_l3(self) -> None:
        offenders = [
            f"{doc.name}:{number}"
            for doc in SHIPPED_DOCS
            for number, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1)
            if RANGE_TOKEN.search(line)
        ]
        self.assertEqual(offenders, [], msg="shipped docs must teach only the optional [entry]")

    def test_managed_block_does_not_teach_l1_to_l3(self) -> None:
        block = build_agents_managed_block(
            languages=("python",), packs=("core/base.md",), verify_commands=()
        )
        self.assertIsNone(RANGE_TOKEN.search(block), msg=block)
        self.assertIn("[entry]", block)

    def test_base_names_the_two_warn_rows_as_checked(self) -> None:
        base_text = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
        self.assertIn("`CANON-01/l0-caller` [checked]", base_text)
        self.assertIn("`CANON-01/tag-lookalike` [checked]", base_text)

    def test_digest_and_base_both_say_the_tag_is_optional(self) -> None:
        for doc in (ROOT_DIR / "core" / "digest.md", ROOT_DIR / "core" / "base.md"):
            text = doc.read_text(encoding="utf-8")
            self.assertIn("Optional `# [entry]`", text, msg=doc.name)
            self.assertNotIn("require_tier_tags", text, msg=doc.name)

    def test_flag_help_does_not_name_the_four_tags(self) -> None:
        from topdown.shell.cli_commands import TIER_TAGS_HELP

        self.assertIsNone(RANGE_TOKEN.search(TIER_TAGS_HELP), msg=TIER_TAGS_HELP)
        self.assertNotIn("[L3]", TIER_TAGS_HELP)

    def test_base_keeps_the_per_file_depth_rule_and_pure_core(self) -> None:
        base_text = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
        self.assertIn("no cross-file edges", base_text)
        self.assertIn("Pure core, I/O in the shell", base_text)

    def test_call_depth_message_does_not_teach_l1_to_l3(self) -> None:
        layout_text = (ROOT_DIR / "topdown" / "core" / "rules" / "canon01_layout.py").read_text(
            encoding="utf-8"
        )
        self.assertIsNone(RANGE_TOKEN.search(layout_text))
        self.assertNotIn("L0->L1->L2", layout_text)
        self.assertIn("[entry] does not exempt depth", layout_text)


if __name__ == "__main__":
    unittest.main()
