"""Every documented audit limit has one checklist question in the audit skill, found by its key."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
SKILL_PATH = ROOT_DIR / "skills" / "topdown-audit" / "SKILL.md"
CHECKLIST_START = "## Step 2"
CHECKLIST_END = "## Step 3"
MARKER = re.compile(r"<!-- limit:([a-z0-9-]+) -->")
NUMBERED_ITEM = re.compile(r"^\d+\. ")
# One stable key per documented limit. A checklist line is found by its marker, never by wording.
LIMIT_KEYS: tuple[str, ...] = (
    "interior-mutability",
    "trait-default-chain",
    "accessor-chain",
    "any-receiver-task",
    "cx-window-receiver",
    "callback-family",
    "forged-trust-cache",
    "waiver-moved",
    "same-named-methods",
    "renamed-local-duplicate",
    "marker-protocol",
    "remote-ref-state",
    "shallow-clone",
    "io-layer-tag",
    "tier-depth-split",
    "run-reduce-outside-tca",
    "framework-public-methods",
    "test-or-generated-marker",
    "l0-retag",
)


def _checklist_items() -> list[str]:
    text = SKILL_PATH.read_text(encoding="utf-8")
    section = text[text.index(CHECKLIST_START) : text.index(CHECKLIST_END)]
    return [line for line in section.splitlines() if NUMBERED_ITEM.match(line)]


def _lines_by_key() -> dict[str, list[str]]:
    lines: dict[str, list[str]] = {}
    for item in _checklist_items():
        for key in MARKER.findall(item):
            lines.setdefault(key, []).append(item)
    return lines


class TestAuditLimitChecklist(unittest.TestCase):
    def test_limit_keys_are_unique(self) -> None:
        self.assertEqual(len(LIMIT_KEYS), len(set(LIMIT_KEYS)))

    def test_every_limit_has_exactly_one_checklist_line(self) -> None:
        lines = _lines_by_key()
        for key in LIMIT_KEYS:
            with self.subTest(limit=key):
                self.assertEqual(len(lines.get(key, [])), 1, msg=f"limit {key!r}")

    def test_markers_name_only_known_limits(self) -> None:
        text = SKILL_PATH.read_text(encoding="utf-8")
        unknown = sorted(set(MARKER.findall(text)) - set(LIMIT_KEYS))
        self.assertEqual(unknown, [], msg="markers with no key in LIMIT_KEYS")

    def test_every_limit_line_is_a_question_for_the_reviewer(self) -> None:
        for key, lines in _lines_by_key().items():
            with self.subTest(limit=key):
                question = MARKER.sub("", lines[0]).rstrip()
                self.assertTrue(question.endswith("?"), msg=question)


if __name__ == "__main__":
    unittest.main()
