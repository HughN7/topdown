"""CANON-01/tag-lookalike: a comment where a tier tag goes that looks like one but is not."""

from __future__ import annotations

import unittest

from tests.unit._oracle import NO_TIER_TAGS_TOML, TIER_TAGS_TOML, check_source
from topdown.core.rule_rows import CHECKED_ROWS

PAIR = "{comment}\ndef entry():\n    return helper()\n\n\ndef helper():\n    return 1\n"
SLASH_PAIR = (
    "{comment}\nfunction entry() {{ return helper(); }}\nfunction helper() {{ return 1; }}\n"
)


def _found(comment: str, toml: str | None = None, *, ts: bool = False) -> list:
    template, path = (SLASH_PAIR, "src/mod.ts") if ts else (PAIR, "pkg/mod.py")
    return check_source(template.format(comment=comment), path, toml)


def _lookalikes(found: list) -> list:
    return [item for item in found if item.category == "tag-lookalike"]


class LookalikeTests(unittest.TestCase):
    def test_row_is_a_checked_warn_row(self) -> None:
        row = next(entry for entry in CHECKED_ROWS if entry.key == "CANON-01/tag-lookalike")
        self.assertEqual(row.default_level, "warn")

    def test_tight_forms_warn_at_the_comment(self) -> None:
        for comment in (
            "# [L1]",
            "# [L2] workflow",
            "# [L3] leaf",
            "# [Entry]",
            "# [ENTRY]",
            "# [T0]",
            "# [T3] entry point",
            "# [L4]",
            "# [L9] x",
            "# [l0]",
            "# [l3] y",
        ):
            with self.subTest(comment=comment):
                found = _lookalikes(_found(comment))
                self.assertEqual([(item.line, item.level) for item in found], [(1, "warn")])
                self.assertIn("use [entry] or no tag", found[0].message)

    def test_slash_comments_count_too(self) -> None:
        self.assertEqual(len(_lookalikes(_found("// [T1]", ts=True))), 1)
        self.assertEqual(len(_lookalikes(_found("// [L2]", ts=True))), 1)

    def test_ordinary_and_valid_tags_are_left_alone(self) -> None:
        for comment in (
            "# [x] done",
            "# [entry]",
            "# [L0]",
            "# [T10]",
            "# [T4]",
            "# [T9]",
            "# [L4x]",
            "# TODO [T0]",
            "# [T]",
            "# [ ]",
        ):
            with self.subTest(comment=comment):
                self.assertEqual(_lookalikes(_found(comment)), [])

    def test_only_where_a_tag_would_go(self) -> None:
        source = "def entry():\n    # [T0]\n    return 1\n"
        self.assertEqual(_lookalikes(check_source(source, "pkg/mod.py", None)), [])

    def test_require_tier_tags_setting_does_not_silence_lookalike(self) -> None:
        self.assertEqual(len(_lookalikes(_found("# [T0]", TIER_TAGS_TOML))), 1)
        self.assertEqual(len(_lookalikes(_found("# [L1]", NO_TIER_TAGS_TOML))), 1)


if __name__ == "__main__":
    unittest.main()
