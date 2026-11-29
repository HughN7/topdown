"""Phase 4 Task 4.1: the evals/ skeleton exists as a placeholder only (spec §10.2)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
EVALS_DIR = ROOT_DIR / "evals"
README_PATH = EVALS_DIR / "README.md"
TEMPLATE_PATH = EVALS_DIR / "tasks" / "TEMPLATE.md"
SEEDS_README_PATH = EVALS_DIR / "seeds" / "README.md"
PLACEHOLDER_STATUS = "Status: placeholder. No runner and no spend in Wave 7 (spec §10.2)."
TEMPLATE_HEADINGS = (
    "Seed",
    "Prompt",
    "Hidden acceptance tests",
    "Turn cap",
    "Metrics collected",
    "Held out (release only): yes/no",
)


class EvalsPlaceholderTest(unittest.TestCase):
    def test_evals_placeholder_present(self) -> None:
        self.assertTrue(README_PATH.is_file(), "evals/README.md is missing")
        self.assertTrue(TEMPLATE_PATH.is_file(), "evals/tasks/TEMPLATE.md is missing")
        self.assertTrue(SEEDS_README_PATH.is_file(), "evals/seeds/README.md is missing")

        readme_lines = README_PATH.read_text(encoding="utf-8").splitlines()
        self.assertIn(PLACEHOLDER_STATUS, readme_lines)

        template_lines = TEMPLATE_PATH.read_text(encoding="utf-8").splitlines()
        for heading in TEMPLATE_HEADINGS:
            self.assertIn(f"## {heading}", template_lines)
