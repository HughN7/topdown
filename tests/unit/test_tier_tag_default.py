"""require_tier_tags defaults to false; an explicit true keeps the full requirement everywhere."""

from __future__ import annotations

import unittest

from tests.unit._oracle import TIER_TAGS_TOML, check_source, parse
from tests.unit.test_config_origin import _basis, _tiers
from topdown.core.config import ThresholdConfig, TopdownConfig, load_config_from_toml
from topdown.shell.hook_basis import evaluate_under

UNTAGGED_PAIR = "def entry():\n    return helper()\n\n\ndef helper():\n    return 1\n"


def _missing(found: list) -> list[str]:
    return [item.message for item in found if "missing a tier signpost" in item.message]


class DefaultTests(unittest.TestCase):
    def test_default_is_false_everywhere(self) -> None:
        self.assertFalse(ThresholdConfig().require_tier_tags)
        self.assertFalse(load_config_from_toml(None, "/repo")[0].thresholds.require_tier_tags)
        self.assertFalse(load_config_from_toml("", "/repo")[0].thresholds.require_tier_tags)

    def test_untagged_module_is_clean_by_default_and_blocked_when_true(self) -> None:
        self.assertEqual(_missing(check_source(UNTAGGED_PAIR, "pkg/mod.py", None)), [])
        self.assertEqual(
            len(_missing(check_source(UNTAGGED_PAIR, "pkg/mod.py", TIER_TAGS_TOML))), 2
        )


class HookBasisTests(unittest.TestCase):
    def _findings(self, approved: TopdownConfig, disk: TopdownConfig) -> list[str]:
        parsed = parse(UNTAGGED_PAIR, "a.py")
        return _missing(list(evaluate_under(parsed, _basis(approved, disk, "trust"))))

    def test_disk_true_to_false_is_still_judged_true_when_approved_is_true(self) -> None:
        self.assertEqual(len(self._findings(_tiers(True), _tiers(False))), 2)

    def test_disk_true_is_used_when_approved_is_the_default(self) -> None:
        self.assertEqual(len(self._findings(TopdownConfig(), _tiers(True))), 2)

    def test_default_on_both_sides_asks_for_nothing(self) -> None:
        self.assertEqual(self._findings(TopdownConfig(), TopdownConfig()), [])


if __name__ == "__main__":
    unittest.main()
