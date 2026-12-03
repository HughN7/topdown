"""Both always-loaded agent docs tell agents not to edit topdown.toml unasked."""

from __future__ import annotations

import unittest

from topdown.shell.managed_docs import (
    CONFIG_LINE,
    build_agents_managed_block,
    build_cursor_rule_mdc,
)


class ConfigLineTests(unittest.TestCase):
    def test_both_agent_docs_carry_the_line_once(self) -> None:
        block = build_agents_managed_block(
            languages=("python",),
            packs=("core/base.md",),
            verify_commands=("pytest",),
            pure_dirs=("core",),
            shell_dirs=("shell",),
        )
        self.assertEqual(block.splitlines().count(CONFIG_LINE), 1)
        self.assertLessEqual(len(block.splitlines()), 30)
        self.assertEqual(build_cursor_rule_mdc(()).splitlines().count(CONFIG_LINE), 1)
        self.assertIn("`topdown.toml`", CONFIG_LINE)
        self.assertIn("unless a person asked", CONFIG_LINE)


if __name__ == "__main__":
    unittest.main()
