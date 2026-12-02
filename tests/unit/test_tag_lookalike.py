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

    def test_tight_forms_warn_at_the_comment_when_tags_are_optional(self) -> None:
        for comment in ("# [T0]", "# [T3] entry point", "# [L4]", "# [L9] x", "# [l0]", "# [l3] y"):
            with self.subTest(comment=comment):
                found = _lookalikes(_found(comment))
                self.assertEqual([(item.line, item.level) for item in found], [(1, "warn")])
                self.assertIn("use [L0] or no tag", found[0].message)

    def test_slash_comments_count_too(self) -> None:
        self.assertEqual(len(_lookalikes(_found("// [T1]", ts=True))), 1)

    def test_ordinary_bracketed_comments_are_left_alone(self) -> None:
        for comment in (
            "# [x] done",
            "# [L0]",
            "# [L1]",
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

    def test_required_tags_fold_the_advice_into_the_missing_tag_message(self) -> None:
        found = _found("# [T0]", TIER_TAGS_TOML)
        self.assertEqual(_lookalikes(found), [])
        missing = [item for item in found if "missing a tier signpost" in item.message]
        self.assertTrue(missing)
        folded = [item for item in missing if "'[T0]' is not a tier tag" in item.message]
        self.assertEqual([item.line for item in folded], [2])
        self.assertIn("[L0], [L1], [L2], [L3]", folded[0].message)

    def test_explicit_false_behaves_like_the_default(self) -> None:
        self.assertEqual(len(_lookalikes(_found("# [T0]", NO_TIER_TAGS_TOML))), 1)


if __name__ == "__main__":
    unittest.main()
