# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape
"""CANON-07/edit-narration: comments that narrate the edit, found from tree-sitter comment nodes."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation
from topdown.core.rule_levels import apply_levels
from topdown.core.rule_table import ROWS_BY_KEY

from ._oracle import check_source

EDIT_KEY = "CANON-07/edit-narration"
NARRATION_MESSAGE = (
    'Comment narrates the edit ("{excerpt}") -> delete it, or say why the code is this way.'
)
# (path, source, expected line) per comment kind: line and block comments in every language.
# Go needs its package clause, so its comment sits on line 3.
NARRATION_SNIPPETS: dict[str, tuple[str, str, int]] = {
    "python": ("mod.py", "# now uses the cache\ndef lookup(alpha):\n    return alpha\n", 1),
    "typescript": ("mod.ts", "// now uses the cache\nexport function lookup(alpha: number): number {\n  return alpha;\n}\n", 1),
    "tsx": ("mod.tsx", "// now uses the cache\nexport function lookup(alpha: number): number {\n  return alpha;\n}\n", 1),
    "javascript-block": ("mod.js", "/* now uses the cache */\nexport function lookup(alpha) {\n  return alpha;\n}\n", 1),
    "rust-line": ("mod.rs", "// now uses the cache\npub fn lookup(alpha: i32) -> i32 {\n    alpha\n}\n", 1),
    "rust-block": ("mod.rs", "/* now uses the cache */\npub fn lookup(alpha: i32) -> i32 {\n    alpha\n}\n", 1),
    "swift-line": ("mod.swift", "// now uses the cache\nfunc lookup(alpha: Int) -> Int {\n    return alpha\n}\n", 1),
    "swift-block": ("mod.swift", "/* now uses the cache */\nfunc lookup(alpha: Int) -> Int {\n    return alpha\n}\n", 1),
    "go": ("mod.go", "package mod\n\n// now uses the cache\nfunc lookup(alpha int) int {\n\treturn alpha\n}\n", 3),
    "c-block": ("mod.c", "/* now uses the cache */\nint lookup(int alpha) {\n    return alpha;\n}\n", 1),
    "zig": ("mod.zig", "// now uses the cache\npub fn lookup(alpha: i32) i32 {\n    return alpha;\n}\n", 1),
}  # fmt: skip


# [L0] Narration Violations (CANON-07 Only) For One Source
def narration_findings(source: str, path: str) -> list[Violation]:
    return [entry for entry in check_source(source, path) if entry.rule == "CANON-07"]


class EditNarrationTests(unittest.TestCase):
    def test_now_uses_flagged(self) -> None:
        source = "# now uses the cache\ndef lookup(alpha):\n    return alpha\n"
        found = narration_findings(source, "mod.py")
        self.assertEqual([(entry.line, entry.category) for entry in found], [(1, "edit-narration")])
        self.assertEqual(found[0].message, NARRATION_MESSAGE.format(excerpt="now uses the cache"))

    def test_why_comments_with_narration_words_not_flagged(self) -> None:
        for comment in (
            "// Now the cache is warmed before first paint, so scrolling never stalls.",
            "// No longer than 80 columns: the terminal wraps otherwise.",
            "/// Previously-focused pane id, restored on close.",
            "// Now that the lock is held, the read is safe.",
        ):
            with self.subTest(comment=comment):
                source = f"{comment}\npub fn lookup(alpha: i32) -> i32 {{\n    alpha\n}}\n"
                self.assertEqual(narration_findings(source, "mod.rs"), [])

    def test_previously_and_no_longer_narration_flagged(self) -> None:
        for comment in ("# previously this retried", "# no longer retries on timeout"):
            with self.subTest(comment=comment):
                source = f"{comment}\ndef lookup(alpha):\n    return alpha\n"
                self.assertEqual(
                    [entry.line for entry in narration_findings(source, "mod.py")], [1]
                )

    def test_changed_x_to_y_flagged(self) -> None:
        source = "# changed x to y\ndef lookup(alpha):\n    return alpha\n"
        self.assertEqual([entry.line for entry in narration_findings(source, "mod.py")], [1])

    def test_why_comment_ok(self) -> None:
        source = "# cache because the API is rate-limited\ndef lookup(alpha):\n    return alpha\n"
        self.assertEqual(narration_findings(source, "mod.py"), [])

    def test_tier_tag_not_flagged(self) -> None:
        tagged = "# [L0] Entry\ndef entry(alpha):\n    return alpha\n"
        waived = '# topdown-ignore(LLM-06 reason="now uses the cache")\ndef entry(alpha):\n    return alpha\n'
        self.assertEqual(narration_findings(tagged, "mod.py"), [])
        self.assertEqual(narration_findings(waived, "mod.py"), [])

    def test_level_warn(self) -> None:
        source = "# now uses the cache\ndef lookup(alpha):\n    return alpha\n"
        found = narration_findings(source, "mod.py")
        self.assertEqual(ROWS_BY_KEY[EDIT_KEY].default_level, "warn")
        self.assertEqual([entry.level for entry in apply_levels(found, {})], ["warn"])

    def test_excerpt_is_first_forty_characters(self) -> None:
        source = "# now uses the cache because the old loader was slow\ndef lookup(alpha):\n    return alpha\n"
        found = narration_findings(source, "mod.py")
        self.assertEqual(
            [entry.message for entry in found],
            [NARRATION_MESSAGE.format(excerpt="now uses the cache because the old loade")],
        )

    def test_trailing_comment_after_code_flagged(self) -> None:
        source = "def lookup(alpha):\n    return alpha  # now uses the cache\n"
        self.assertEqual([entry.line for entry in narration_findings(source, "mod.py")], [2])

    def test_string_text_is_not_a_comment(self) -> None:
        source = 'NOTE = "# now uses the cache"\n'
        self.assertEqual(narration_findings(source, "mod.py"), [])

    def test_every_language_flags_its_comment_nodes(self) -> None:
        for name, (path, source, expected_line) in NARRATION_SNIPPETS.items():
            with self.subTest(language=name):
                found = narration_findings(source, path)
                self.assertEqual([entry.line for entry in found], [expected_line])


if __name__ == "__main__":
    unittest.main()
