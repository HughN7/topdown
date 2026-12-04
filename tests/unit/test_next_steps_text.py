"""Init next steps tell the agent a human controls config; they never mention `topdown trust`."""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.unit._phrases import BANNED_TRUST_PHRASES
from topdown.shell.init_scan import RepoScan
from topdown.shell.init_toml import build_next_steps
from topdown.shell.stop_report import PENDING_HEADER


def _steps(*, svelte: bool, boundaries: bool) -> str:
    scan = RepoScan(
        root_dir=Path("."),
        languages=("python",),
        frameworks=("svelte",) if svelte else (),
        recommended_zones=(),
        existing_agent_files=(),
        suggested_excludes=(),
    )
    return "\n".join(build_next_steps(scan, ("core/base.md",), boundaries))


class TestTrustWording(unittest.TestCase):
    def test_next_steps_have_no_banned_phrases(self) -> None:
        for svelte in (False, True):
            for boundaries in (False, True):
                text = _steps(svelte=svelte, boundaries=boundaries).lower()
                for phrase in BANNED_TRUST_PHRASES:
                    with self.subTest(phrase=phrase, svelte=svelte, boundaries=boundaries):
                        self.assertNotIn(phrase, text)

    def test_next_steps_say_commit_and_push(self) -> None:
        self.assertIn("commit and push", _steps(svelte=False, boundaries=False))

    def test_block_messages_say_a_human(self) -> None:
        self.assertIn("until a human approves it", PENDING_HEADER)
        self.assertNotIn("until approved", PENDING_HEADER)


if __name__ == "__main__":
    unittest.main()
