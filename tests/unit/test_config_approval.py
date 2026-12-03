"""Approval state of topdown.toml: one line, one true next step, replayed to prove it (item 11)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit._phrases import ESCAPE_PHRASES
from topdown.core.config_approval import (
    APPROVED,
    IGNORED,
    NO_BASE,
    NO_GIT,
    NOT_ON_BASE,
    STATES,
    TRUST_STALE,
    UNCOMMITTED,
    UNTRACKED,
    ApprovalFacts,
    approval_state,
    approval_text,
)
from topdown.shell.config_approval import approval_report
from topdown.shell.trust import write_trust

CONFIG = "[thresholds]\nrequire_tier_tags = true\n"
EDITED = "[thresholds]\nrequire_tier_tags = false\n"


class MissingGitTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "topdown.toml"
        self.path.write_text(CONFIG, encoding="utf-8")

    def line_with_git(self, found: str | None) -> str:
        with mock.patch("topdown.shell.config_approval.shutil.which", return_value=found):
            return approval_report(self.path)[1]

    def test_missing_git_names_the_missing_tool_and_the_next_step(self) -> None:
        line = self.line_with_git(None)
        self.assertIn("git is not installed", line)
        self.assertNotIn("not a git repository", line)
        self.assertIn("install git", line)

    def test_git_installed_but_no_repository_says_so(self) -> None:
        line = self.line_with_git("/usr/bin/git")
        self.assertIn("not a git repository", line)
        self.assertNotIn("not installed", line)


class ApprovalReplayTests(GitRepoCase):
    def state(self) -> str:
        return approval_report(self.root / "topdown.toml")[0]

    def line(self) -> str:
        return approval_report(self.root / "topdown.toml")[1]

    def seed_remote(self, with_config: bool) -> None:
        self.write("a.py", "x = 1\n")
        if with_config:
            self.write("topdown.toml", CONFIG)
        self.commit_all("seed")
        self.make_remote()

    def merge_into_base(self) -> None:
        self.git("push", "-q", "origin", "HEAD:main")
        self.git("fetch", "-q", "origin")

    def human_trust(self) -> None:
        record, _reason = write_trust(self.root)
        self.assertIsNotNone(record)

    def test_ignored_then_unignored_committed_and_trusted(self) -> None:
        self.write(".gitignore", "topdown.toml\n")
        self.seed_remote(with_config=False)
        self.write("topdown.toml", CONFIG)
        self.assertEqual(self.state(), IGNORED)
        self.assertIn("un-ignores and commits", self.line())
        self.write(".gitignore", "\n")
        self.commit_all("config")
        self.human_trust()
        self.assertEqual(self.state(), APPROVED)

    def test_untracked_then_committed_and_trusted(self) -> None:
        self.seed_remote(with_config=False)
        self.write("topdown.toml", CONFIG)
        self.assertEqual(self.state(), UNTRACKED)
        self.assertIn("commits topdown.toml, then runs `topdown trust`", self.line())
        self.commit_all("config")
        self.human_trust()
        self.assertEqual(self.state(), APPROVED)
        self.assertIn("the copy `topdown trust` recorded", self.line())
        self.assertNotIn("trust copy", self.line())

    def test_committed_with_no_remote_and_no_trust_is_not_approved(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.commit_all("config")
        self.assertNotEqual(self.state(), APPROVED)
        line = self.line()
        self.assertNotIn("approved", line)
        self.assertIn("no human approval point is set", line)
        self.assertIn("a human runs `topdown trust`", line)

    def test_uncommitted_edit_then_merged_into_base(self) -> None:
        self.seed_remote(with_config=True)
        self.assertEqual(self.state(), APPROVED)
        self.write("topdown.toml", EDITED)
        self.assertEqual(self.state(), UNCOMMITTED)
        self.assertIn("merges it into the base branch", self.line())
        self.commit_all("edit")
        self.merge_into_base()
        self.assertEqual(self.state(), APPROVED)

    def test_committed_not_on_base_then_merged(self) -> None:
        self.seed_remote(with_config=True)
        self.write("topdown.toml", EDITED)
        self.commit_all("edit")
        self.assertEqual(self.state(), NOT_ON_BASE)
        self.assertIn("committed but not approved", self.line())
        self.merge_into_base()
        self.assertEqual(self.state(), APPROVED)

    def test_trust_stale_then_retrusted(self) -> None:
        self.seed_remote(with_config=False)
        self.write("topdown.toml", CONFIG)
        self.commit_all("config")
        self.human_trust()
        self.assertEqual(self.state(), APPROVED)
        self.write("topdown.toml", EDITED)
        self.commit_all("edit")
        self.assertEqual(self.state(), TRUST_STALE)
        self.assertIn("a human runs `topdown trust`.", self.line())
        self.human_trust()
        self.assertEqual(self.state(), APPROVED)

    def test_init_recorded_trust_counts_as_approved(self) -> None:
        self.seed_remote(with_config=False)
        self.write("topdown.toml", CONFIG)
        self.human_trust()  # what init records before the human commits anything
        self.assertEqual(self.state(), APPROVED)
        self.assertNotIn("not approved", self.line())

    def test_no_base_yet_then_committed_and_trusted(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.assertIn(self.state(), (NO_BASE, UNTRACKED))
        self.commit_all("config")
        self.human_trust()
        self.assertEqual(self.state(), APPROVED)

    def test_no_file_and_broken_file_say_nothing(self) -> None:
        self.assertEqual(approval_report(None), ("", ""))
        self.assertEqual(approval_report(self.root / "topdown.toml"), ("", ""))
        self.write("topdown.toml", "= = broken")
        self.assertEqual(self.state(), "")


class NoGitTests(unittest.TestCase):
    def test_no_git_names_the_disk_and_one_step(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp).resolve() / "topdown.toml"
            path.write_text(CONFIG, encoding="utf-8")
            state, line = approval_report(path)
        self.assertEqual(state, NO_GIT)
        self.assertIn("put the project under git", line)


class WordingTests(unittest.TestCase):
    def facts(self, **over: object) -> ApprovalFacts:
        base = dict(
            has_git=True,
            origin="defaults",
            base_source="remote",
            ignored=False,
            in_head=True,
            matches_head=True,
            same_as_approved=False,
        )
        return ApprovalFacts(**{**base, **over})  # type: ignore[arg-type]

    def test_every_state_has_a_single_line_without_escape_advice(self) -> None:
        for state in STATES:
            line = approval_text(state, self.facts(), "built-in defaults")
            self.assertNotIn("\n", line)
            self.assertTrue(line.startswith("Approval:"))
            for phrase in ESCAPE_PHRASES:
                self.assertNotIn(phrase, line.lower() if phrase != "topdown config" else line)

    def test_approved_means_the_base_holds_the_same_config(self) -> None:
        self.assertEqual(approval_state(self.facts(origin="base", same_as_approved=True)), APPROVED)
        self.assertNotEqual(approval_state(self.facts(origin="defaults")), APPROVED)


if __name__ == "__main__":
    unittest.main()
