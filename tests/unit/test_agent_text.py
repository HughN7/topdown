"""Agent-facing text is honest: core/base.md labels the empty-catch rule as partial, gives no
opt-out advice, and states the project's order direction."""

from __future__ import annotations

import unittest
from pathlib import Path

from topdown.core.rule_table import ROWS_BY_KEY
from topdown.shell.init_toml import StarterSettings, build_starter_toml
from topdown.shell.managed_docs import build_agents_managed_block

ROOT_DIR = Path(__file__).resolve().parents[2]
BASE_DOC = ROOT_DIR / "core" / "base.md"
AGENT_DOCS: tuple[Path, ...] = (
    BASE_DOC,
    *sorted((ROOT_DIR / "skills").glob("**/SKILL.md")),
    *sorted((ROOT_DIR / "languages").glob("*.md")),
    *sorted((ROOT_DIR / "zones").glob("*.md")),
    *sorted((ROOT_DIR / "guides").glob("*.md")),
)
EMPTY_CATCH_TAG = (
    "`LLM-02/empty-catch` [partial: catch handlers in Python, TS/JS and Swift; "
    "no Rust, Go, C or Zig detector]"
)


ESCAPE_PHRASES = (
    "opt out",
    "set any rule",
    "config disable",
    "topdown uninstall",
    "topdown setup",
    "topdown config",
)


class TestBaseHonesty(unittest.TestCase):
    def test_empty_catch_is_partial(self) -> None:
        base_text = BASE_DOC.read_text(encoding="utf-8")
        self.assertIn(EMPTY_CATCH_TAG, base_text)
        self.assertEqual(ROWS_BY_KEY["LLM-02/empty-catch"].label, "partial")

    def test_no_opt_out_advice_in_agent_text(self) -> None:
        offenders = [
            path.relative_to(ROOT_DIR).as_posix()
            for path in AGENT_DOCS
            if "config disable" in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(offenders, [], msg="agent-facing docs must not advise opting out")

    def test_generated_toml_and_managed_block_suggest_no_escape(self) -> None:
        managed = build_agents_managed_block(
            languages=("python",), packs=("core/base.md",), verify_commands=("pytest",)
        )
        starter = build_starter_toml(StarterSettings())
        for text in (managed, starter):
            for phrase in ESCAPE_PHRASES:
                self.assertNotIn(phrase, text)
        self.assertIn("a human", starter)
        self.assertIn("`topdown trust`", starter)

    def test_base_states_order_direction(self) -> None:
        base_lines = BASE_DOC.read_text(encoding="utf-8").splitlines()
        order_lines = [line for line in base_lines if "CANON-01/order" in line]
        self.assertEqual(len(order_lines), 1, msg="expected one CANON-01/order line in base.md")
        order_line = order_lines[0]
        for word in ("callers-first", "callees-first", "order"):
            self.assertIn(word, order_line)


if __name__ == "__main__":
    unittest.main()
