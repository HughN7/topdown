"""Top-level `order` config key: callers-first | callees-first, set once per project (Wave 8)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.shell.config_cmd import config_payload, format_config_text


class OrderConfigTests(unittest.TestCase):
    def test_default_is_callers_first(self) -> None:
        for text in (None, "exclude_dirs = []\n"):
            with self.subTest(text=text):
                config, error = load_config_from_toml(text, "/r")
                self.assertEqual(config.order, "callers-first")
                self.assertIsNone(error)

    def test_top_level_callees_first(self) -> None:
        config, error = load_config_from_toml('order = "callees-first"\n', "/r")
        self.assertEqual(config.order, "callees-first")
        self.assertIsNone(error)

    def test_invalid_value_is_an_error(self) -> None:
        expected = 'Invalid topdown.toml: order must be "callers-first" or "callees-first".'
        for text in ('order = "bottom-up"\n', "order = 1\n"):
            with self.subTest(text=text):
                _config, error = load_config_from_toml(text, "/r")
                self.assertEqual(error, expected)

    def test_rejected_inside_workspace(self) -> None:
        _config, error = load_config_from_toml('[workspace]\norder = "callees-first"\n', "/r")
        self.assertEqual(
            error,
            "Invalid topdown.toml: order cannot be set in [workspace]; "
            "each project sets it once in its own topdown.toml.",
        )

    def test_rejected_inside_thresholds(self) -> None:
        _config, error = load_config_from_toml('[thresholds]\norder = "callees-first"\n', "/r")
        self.assertEqual(
            error,
            "Invalid topdown.toml: order is a top-level key; it cannot be set in [thresholds].",
        )

    def test_rejected_in_overrides(self) -> None:
        expected = (
            "Invalid topdown.toml: [[overrides]] entry 1: order is set once per project "
            "in its own topdown.toml, not per path."
        )
        for text in (
            '[[overrides]]\npaths = ["src/**"]\norder = "callees-first"\n',
            '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\norder = "callees-first"\n',
        ):
            with self.subTest(text=text):
                _config, error = load_config_from_toml(text, "/r")
                self.assertEqual(error, expected)

    def test_not_inherited_from_workspace_root(self) -> None:
        config, error = load_config_from_toml(
            "exclude_dirs = []\n",
            "/r/pkg",
            workspace={"order": "callees-first", "workspace": {}},
            workspace_base="pkg",
        )
        self.assertEqual(config.order, "callers-first")
        self.assertIsNone(error)

    def test_package_sets_its_own(self) -> None:
        config, error = load_config_from_toml(
            'order = "callees-first"\n',
            "/r/pkg",
            workspace={"order": "callers-first", "workspace": {}},
            workspace_base="pkg",
        )
        self.assertEqual(config.order, "callees-first")
        self.assertIsNone(error)

    def test_config_show_lists_order(self) -> None:
        payload = config_payload(TopdownConfig(order="callees-first"), None)
        self.assertEqual(payload["order"], "callees-first")
        self.assertIn('order = "callees-first"', format_config_text(payload).splitlines())


if __name__ == "__main__":
    unittest.main()
