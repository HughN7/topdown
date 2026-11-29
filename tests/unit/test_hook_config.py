"""Pins the [hook] config table: defaults, block_on modes, budget_ms and log checks (Task 1.3)."""

from __future__ import annotations

import unittest

from topdown.core.config import load_config_from_toml
from topdown.core.hook_config import HookConfig, parse_hook_config
from topdown.shell.config_cmd import config_payload, format_config_text


class HookConfigTests(unittest.TestCase):
    def test_defaults(self) -> None:
        config, err = parse_hook_config(None)
        self.assertIsNone(err)
        self.assertEqual(config, HookConfig(block_on="new", budget_ms=1500, log=True))

    def test_touched(self) -> None:
        config, err = parse_hook_config({"block_on": "touched", "budget_ms": 900, "log": False})
        self.assertIsNone(err)
        self.assertEqual(config, HookConfig(block_on="touched", budget_ms=900, log=False))

    def test_bad_block_on(self) -> None:
        config, err = parse_hook_config({"block_on": "some"})
        self.assertEqual(err, '[hook] block_on must be one of "new", "touched", "all".')
        self.assertEqual(config, HookConfig())

    def test_bad_budget(self) -> None:
        for bad in (0, -5, "1500", 1.5, True):
            with self.subTest(bad=bad):
                _, err = parse_hook_config({"budget_ms": bad})
                self.assertEqual(err, "[hook] budget_ms must be a positive integer.")

    def test_bad_log(self) -> None:
        _, err = parse_hook_config({"log": "yes"})
        self.assertEqual(err, "[hook] log must be a boolean.")

    def test_table_must_be_a_table(self) -> None:
        _, err = parse_hook_config(3)
        self.assertEqual(err, "[hook] must be a table.")

    def test_load_config_reads_hook_table(self) -> None:
        cfg, err = load_config_from_toml('[hook]\nblock_on = "all"\n', "/repo")
        self.assertIsNone(err)
        self.assertEqual(cfg.hook.block_on, "all")
        self.assertEqual(cfg.hook.budget_ms, 1500)

    def test_load_config_rejects_bad_hook_table(self) -> None:
        _, err = load_config_from_toml("[hook]\nlog = 1\n", "/repo")
        self.assertEqual(err, "Invalid topdown.toml: [hook] log must be a boolean.")

    def test_config_show_lists_hook(self) -> None:
        cfg, _ = load_config_from_toml("[hook]\nbudget_ms = 900\n", "/repo")
        payload = config_payload(cfg, None)
        self.assertEqual(payload["hook"], {"block_on": "new", "budget_ms": 900, "log": True})
        self.assertIn("[hook]", format_config_text(payload))
