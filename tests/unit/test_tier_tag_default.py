"""`require_tier_tags` is retired: true, false, and absent all behave identically."""

from __future__ import annotations

import unittest

from tests.unit._oracle import TIER_TAGS_TOML, check_source, parse
from tests.unit.test_config_origin import _basis
from topdown.core.config import ThresholdConfig, TopdownConfig, load_config_from_toml
from topdown.shell.hook_basis import evaluate_under

UNTAGGED_PAIR = "def entry():\n    return helper()\n\n\ndef helper():\n    return 1\n"


class DefaultTests(unittest.TestCase):
    def test_require_tier_tags_field_is_removed(self) -> None:
        self.assertFalse(hasattr(ThresholdConfig(), "require_tier_tags"))

    def test_true_false_and_absent_all_load_without_error_and_match(self) -> None:
        for text in (
            None,
            "",
            "[thresholds]\nrequire_tier_tags = true\n",
            "[thresholds]\nrequire_tier_tags = false\n",
            "require_tier_tags = true\n",
            '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\nrequire_tier_tags = true\n',
        ):
            with self.subTest(text=text):
                config, error = load_config_from_toml(text, "/repo")
                self.assertIsNone(error)
                self.assertEqual(config.thresholds, ThresholdConfig())

    def test_untagged_module_is_clean_regardless_of_require_tier_tags(self) -> None:
        self.assertEqual(check_source(UNTAGGED_PAIR, "pkg/mod.py", None), [])
        self.assertEqual(check_source(UNTAGGED_PAIR, "pkg/mod.py", TIER_TAGS_TOML), [])
        self.assertEqual(
            check_source(UNTAGGED_PAIR, "pkg/mod.py", "[thresholds]\nrequire_tier_tags = false\n"),
            [],
        )


class HookBasisTests(unittest.TestCase):
    def test_hook_basis_emits_no_missing_tag_findings(self) -> None:
        parsed = parse(UNTAGGED_PAIR, "a.py")
        found = list(evaluate_under(parsed, _basis(TopdownConfig(), TopdownConfig(), "base")))
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
