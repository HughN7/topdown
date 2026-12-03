"""The human-only audit is named in the guides, the CHANGELOG, the setup prompt, the next steps and
the managed block, and every place says it is for Claude Code only."""

from __future__ import annotations

import unittest
from pathlib import Path

from topdown.shell.init_scan import RepoScan
from topdown.shell.init_toml import build_next_steps
from topdown.shell.managed_docs import HUMAN_AUDIT_LINE, build_agents_managed_block
from topdown.shell.setup_prompts import SKILLS_PROMPT

ROOT_DIR = Path(__file__).resolve().parents[2]
CLI_GUIDE = ROOT_DIR / "guides" / "cli.md"
CONFIG_GUIDE = ROOT_DIR / "guides" / "configuration.md"
CHANGELOG = ROOT_DIR / "CHANGELOG.md"
AUDIT_COMMAND_LINE_PREFIX = "topdown audit "
AUDIT_PLAIN_WORDS = (
    "re-checks everything changed since a commit with no caches and lists every risky move "
    "(waivers, config loosening, trust or ref moves); human-run backstop"
)


def _lines_starting(path: Path, prefix: str) -> list[str]:
    return [
        line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(prefix)
    ]


def _unreleased_section() -> str:
    text = CHANGELOG.read_text(encoding="utf-8")
    start = text.index("## 0.9.0")
    end = text.index("\n## 0.8.0", start)
    return text[start:end]


class TestGuideAuditEntries(unittest.TestCase):
    def test_skills_row_names_audit_as_human_only(self) -> None:
        rows = _lines_starting(CONFIG_GUIDE, "| **Skills**")
        self.assertEqual(len(rows), 1)
        self.assertIn("skills/topdown-audit/SKILL.md", rows[0])
        self.assertIn("`/topdown-audit`", rows[0])
        self.assertIn("human-only", rows[0])
        for harness in ("Claude Code", "OpenCode 2", "Antigravity"):
            self.assertIn(harness, rows[0])

    def test_cli_list_names_audit_with_plain_words(self) -> None:
        lines = _lines_starting(CLI_GUIDE, AUDIT_COMMAND_LINE_PREFIX)
        self.assertEqual(len(lines), 1)
        self.assertIn("topdown audit [path] --since <commit> [--json]", lines[0])
        self.assertIn(AUDIT_PLAIN_WORDS, lines[0])

    def test_legacy_audit_section_has_a_human_only_bullet(self) -> None:
        text = CLI_GUIDE.read_text(encoding="utf-8")
        section = text[text.index("## Legacy Codebase Audit") : text.index("## Troubleshooting")]
        self.assertIn("skills/topdown-audit/SKILL.md", section)
        self.assertIn("human-only", section)
        self.assertIn("only where the harness can keep it from the model", section)


class TestChangelogUnreleased(unittest.TestCase):
    def test_unreleased_names_the_audit_command_and_skill(self) -> None:
        section = _unreleased_section()
        self.assertIn("`topdown audit [path] --since <commit> [--json]`", section)
        self.assertIn("`/topdown-audit`", section)
        self.assertIn("Claude Code", section)

    def test_unreleased_names_the_three_fixes(self) -> None:
        section = _unreleased_section()
        self.assertIn("pending again", section)
        self.assertIn("encode(to:)", section)
        self.assertIn("A parameter and a return type", section)


class TestPromptAndSetupText(unittest.TestCase):
    def test_skills_prompt_names_audit(self) -> None:
        self.assertIn("topdown-audit is human-only", SKILLS_PROMPT)

    def test_next_steps_name_audit(self) -> None:
        scan = RepoScan(
            root_dir=Path("."),
            languages=("python",),
            frameworks=(),
            recommended_zones=(),
            existing_agent_files=(),
            suggested_excludes=(),
        )
        steps = " ".join(build_next_steps(scan, ("core/base.md",), True))
        self.assertIn("topdown-audit is human-only", steps)


class TestManagedBlockAuditLine(unittest.TestCase):
    def test_block_says_limits_and_gaming_routes_go_to_the_human_audit(self) -> None:
        block = build_agents_managed_block(
            languages=("python",), packs=("core/base.md",), verify_commands=()
        )
        self.assertIn(HUMAN_AUDIT_LINE, block)
        self.assertIn("`/topdown-audit`", block)
        self.assertLessEqual(len(block.splitlines()), 30)


if __name__ == "__main__":
    unittest.main()
