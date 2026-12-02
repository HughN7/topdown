"""CANON-01 and CANON-05 are split into per-check categories, each toggled on its own."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import NO_TIER_TAGS_TOML, TIER_TAGS_TOML, check_source

ORDER_SOURCE = "def helper(): pass\n\n\ndef main():\n    helper()\n"
BIG_FUNCTION = "def big():\n" + "    amount = 1\n" * 90
UNTAGGED_PAIR = "def helper() -> int:\n    return 1\n\n\ndef main() -> int:\n    return helper()\n"
BIG_MODULE = "".join(f"value_{index} = {index}\n" for index in range(801))
BRANCHY = (
    "def branchy(amount: int) -> int:\n    total = 0\n"
    + "".join(f"    if amount == {index}:\n        total = {index}\n" for index in range(16))
    + "    return total\n"
)
ERROR_MODE_TOML = '[thresholds]\ncomplexity_mode = "error"\nrequire_tier_tags = false\n'
OFF_MODE_TOML = '[thresholds]\ncomplexity_mode = "off"\nrequire_tier_tags = false\n'


def _labels(found: list[Violation]) -> set[tuple[str, str | None]]:
    return {(violation.rule, violation.category) for violation in found}


class CategorySplitTests(unittest.TestCase):
    def test_order_category(self) -> None:
        found = check_source(ORDER_SOURCE, "pkg/order.py")
        self.assertIn(("CANON-01", "order"), _labels(found))

    def test_fn_lines_category(self) -> None:
        found = check_source(BIG_FUNCTION, "pkg/big.py")
        self.assertIn(("CANON-01", "fn-lines"), _labels(found))

    def test_tier_tag_category(self) -> None:
        found = check_source(UNTAGGED_PAIR, "pkg/pair.py", TIER_TAGS_TOML)
        self.assertIn(("CANON-01", "tier-tag"), _labels(found))

    def test_file_lines_category(self) -> None:
        found = check_source(BIG_MODULE, "pkg/big_module.py", None)
        self.assertIn(("CANON-01", "file-lines"), _labels(found))

    def test_complexity_category(self) -> None:
        found = check_source(BRANCHY, "pkg/branchy.py", ERROR_MODE_TOML)
        self.assertIn(("CANON-05", "complexity"), _labels(found))

    def test_no_bare_canon01_or_canon05(self) -> None:
        found = [
            *check_source(ORDER_SOURCE, "pkg/order.py"),
            *check_source(BIG_FUNCTION, "pkg/big.py"),
            *check_source(UNTAGGED_PAIR, "pkg/pair.py", None),
            *check_source(BIG_MODULE, "pkg/big_module.py", None),
            *check_source(BRANCHY, "pkg/branchy.py", ERROR_MODE_TOML),
        ]
        bare = [v for v in found if v.rule in {"CANON-01", "CANON-05"} and v.category is None]
        self.assertEqual(bare, [])


class ComplexityGateTests(unittest.TestCase):
    def test_advisory_mode_emits_warn_complexity(self) -> None:
        # Ruling C (Task 0.4): complexity is always active; advisory mode is a warn-level finding
        found = check_source(BRANCHY, "pkg/branchy.py", NO_TIER_TAGS_TOML)
        self.assertIn(("CANON-05", "complexity"), _labels(found))
        self.assertEqual({v.level for v in found if v.category == "complexity"}, {"warn"})

    def test_complexity_mode_off_disables_rule(self) -> None:
        found = check_source(BRANCHY, "pkg/branchy.py", OFF_MODE_TOML)
        self.assertNotIn(("CANON-05", "complexity"), _labels(found))

    def test_legacy_bare_canon05_false_disables_complexity(self) -> None:
        toml_text = ERROR_MODE_TOML + '\n[rules]\n"CANON-05" = false\n'
        found = check_source(BRANCHY, "pkg/branchy.py", toml_text)
        self.assertNotIn(("CANON-05", "complexity"), _labels(found))


class PerCategoryToggleTests(unittest.TestCase):
    def test_category_off_removes_only_that_category(self) -> None:
        toml_text = (
            '[thresholds]\nrequire_tier_tags = false\n[rules]\n"CANON-01/fn-lines" = false\n'
        )
        found = _labels(check_source(BIG_FUNCTION, "pkg/big.py", toml_text))
        self.assertNotIn(("CANON-01", "fn-lines"), found)

    def test_bare_canon01_false_disables_every_canon01_category(self) -> None:
        toml_text = '[thresholds]\nrequire_tier_tags = false\n[rules]\n"CANON-01" = false\n'
        found = _labels(check_source(ORDER_SOURCE, "pkg/order.py", toml_text))
        self.assertFalse({label for label in found if label[0] == "CANON-01"})


if __name__ == "__main__":
    unittest.main()
