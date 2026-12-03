"""Init next steps tell the agent a human approves the trust point; they never tell it to run
`topdown trust` itself."""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.unit._oracle import run_cli
from tests.unit._phrases import BANNED_TRUST_PHRASES
from topdown.shell.init_finish import TRUST_UNCHANGED_MESSAGE
from topdown.shell.init_scan import RepoScan
from topdown.shell.init_toml import build_next_steps
from topdown.shell.stop_report import PENDING_HEADER

HUMAN_TRUST = "a human runs `topdown trust`"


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

    def test_next_steps_say_a_human_runs_trust(self) -> None:
        self.assertIn(HUMAN_TRUST, _steps(svelte=False, boundaries=False))

    def test_trust_help_says_a_human_runs_it(self) -> None:
        done = run_cli("trust", "--help")
        self.assertIn("human", " ".join(done.stdout.split()))

    def test_init_and_block_messages_say_a_human(self) -> None:
        self.assertIn(HUMAN_TRUST, TRUST_UNCHANGED_MESSAGE)
        self.assertIn("until a human approves it", PENDING_HEADER)
        self.assertNotIn("until approved", PENDING_HEADER)


if __name__ == "__main__":
    unittest.main()
