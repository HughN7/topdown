import unittest
from dataclasses import replace

from topdown.core.config import load_config_from_toml
from topdown.core.config_tighten import same_rules, stricter_findings, stricter_hook
from topdown.core.hook_config import HookConfig
from topdown.core.models import Violation

BASE_TOML = "require_tier_tags = false\n"


class ConfigTightenTests(unittest.TestCase):
    def test_stricter_hook_takes_the_blockier_mode_and_the_larger_budget(self) -> None:
        self.assertEqual(
            stricter_hook(HookConfig("new", 1500), HookConfig("all", 1)),
            HookConfig("all", 1500, True),
        )

    def test_stricter_hook_keeps_touched_over_new(self) -> None:
        merged = stricter_hook(HookConfig("touched", 1500), HookConfig("new", 1))
        self.assertEqual(merged.block_on, "touched")
        self.assertEqual(merged.budget_ms, 1500)

    def test_budget_is_floored_at_500_ms(self) -> None:
        self.assertEqual(
            stricter_hook(HookConfig(budget_ms=200), HookConfig(budget_ms=300)).budget_ms, 500
        )

    def test_budget_keeps_a_larger_current_value(self) -> None:
        self.assertEqual(
            stricter_hook(HookConfig(budget_ms=200), HookConfig(budget_ms=9000)).budget_ms, 9000
        )

    def test_logging_on_in_the_approved_config_keeps_it_on(self) -> None:
        self.assertTrue(stricter_hook(HookConfig(log=True), HookConfig(log=False)).log)

    def test_logging_on_only_on_disk_keeps_it_on(self) -> None:
        self.assertTrue(stricter_hook(HookConfig(log=False), HookConfig(log=True)).log)

    def test_logging_is_off_only_when_both_configs_turn_it_off(self) -> None:
        self.assertFalse(stricter_hook(HookConfig(log=False), HookConfig(log=False)).log)

    def test_shared_finding_keeps_current_message_and_blocks_if_either_blocks(self) -> None:
        current_finding = Violation(
            "a.py", 3, "CANON-05", "cur", "nested-ternary", level="warn", symbol="f"
        )
        base_finding = replace(current_finding, message="base", level="block")
        self.assertEqual(
            stricter_findings([current_finding], [base_finding]),
            (replace(current_finding, level="block"),),
        )

    def test_base_only_finding_is_kept_and_sorted_first(self) -> None:
        current_finding = Violation(
            "a.py", 3, "CANON-05", "cur", "nested-ternary", level="warn", symbol="f"
        )
        base_finding = replace(current_finding, message="base", level="block")
        base_only = Violation("a.py", 1, "CANON-01", "x", "order", symbol="g")
        self.assertEqual(
            stricter_findings([current_finding], [base_finding, base_only]),
            (base_only, replace(current_finding, level="block")),
        )

    def test_repeated_key_keeps_every_current_finding(self) -> None:
        first = Violation("a.py", 3, "CANON-05", "one", "nested-ternary", symbol="f")
        second = replace(first, message="two")
        self.assertEqual(stricter_findings([first, second], [first]), (first, second))

    def test_same_rules_ignores_the_root(self) -> None:
        first = load_config_from_toml(BASE_TOML, "/a")[0]
        second = load_config_from_toml(BASE_TOML, "/b")[0]
        self.assertTrue(same_rules(first, second))

    def test_same_rules_sees_a_changed_rule(self) -> None:
        first = load_config_from_toml(BASE_TOML, "/a")[0]
        second = load_config_from_toml(BASE_TOML + '[rules]\n"CANON-05" = "off"\n', "/b")[0]
        self.assertFalse(same_rules(first, second))

    def test_same_rules_sees_a_removed_forbid_edge_or_layer(self) -> None:
        edge = '[[boundaries.forbid]]\nfrom = "shared/**"\nto = "features/**"\n'
        approved = load_config_from_toml(BASE_TOML + edge, "/a")[0]
        on_disk = load_config_from_toml(BASE_TOML, "/a")[0]
        self.assertFalse(same_rules(approved, on_disk))
        layered = load_config_from_toml(BASE_TOML + '[boundaries]\nlayers = ["a", "b"]\n', "/a")[0]
        self.assertFalse(same_rules(layered, on_disk))

    def test_same_rules_ignores_the_hook_table(self) -> None:
        first = load_config_from_toml(BASE_TOML, "/a")[0]
        second = load_config_from_toml(BASE_TOML + "[hook]\nbudget_ms = 1\n", "/b")[0]
        self.assertTrue(same_rules(first, second))
