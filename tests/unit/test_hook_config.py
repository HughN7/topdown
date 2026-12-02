"""Pins the [hook] config table: defaults, block_on modes, budget_ms and log checks (Task 1.3)."""

from __future__ import annotations

import unittest

from topdown.core.config import INVALID_CONFIG_MESSAGE, load_config_from_toml
from topdown.core.hook_config import HOOK_LOG_MESSAGE, HookConfig, parse_hook_config
from topdown.shell.config_cmd import config_payload, format_config_text


class HookConfigTests(unittest.TestCase):
    def test_parse_accepts_defaults_and_overrides(self) -> None:
        cases = (
            (None, HookConfig(block_on="new", budget_ms=1500, log=True)),
            (
                {"block_on": "touched", "budget_ms": 900, "log": False},
                HookConfig(block_on="touched", budget_ms=900, log=False),
            ),
        )
        for table, expected in cases:
            with self.subTest(table=table):
                config, err = parse_hook_config(table)
                self.assertIsNone(err)
                self.assertEqual(config, expected)

    def test_invalid_values_report_the_exact_error(self) -> None:
        budget_error = "[hook] budget_ms must be a positive integer."
        cases = [
            ({"block_on": "some"}, '[hook] block_on must be one of "new", "touched", "all".'),
            ({"log": "yes"}, "[hook] log must be a boolean."),
            (3, "[hook] must be a table."),
            *(({"budget_ms": bad}, budget_error) for bad in (0, -5, "1500", 1.5, True)),
        ]
        for table, message in cases:
            with self.subTest(table=table):
                config, err = parse_hook_config(table)
                self.assertEqual(err, message)
                self.assertEqual(config, HookConfig())

    def test_load_config_reads_and_rejects_the_hook_table(self) -> None:
        cfg, err = load_config_from_toml('[hook]\nblock_on = "all"\n', "/repo")
        self.assertIsNone(err)
        self.assertEqual((cfg.hook.block_on, cfg.hook.budget_ms), ("all", 1500))
        _, err = load_config_from_toml("[hook]\nlog = 1\n", "/repo")
        self.assertEqual(err, INVALID_CONFIG_MESSAGE.format(error=HOOK_LOG_MESSAGE))

    def test_config_show_lists_hook(self) -> None:
        cfg, _ = load_config_from_toml("[hook]\nbudget_ms = 900\n", "/repo")
        payload = config_payload(cfg, None)
        self.assertEqual(payload["hook"], {"block_on": "new", "budget_ms": 900, "log": True})
        self.assertIn("[hook]", format_config_text(payload))
