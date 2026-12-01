"""Setup-health wording: name the real cause of a missing base (N1 linked worktree, N3 remotes)."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase
from tests.unit._phrases import BANNED_TRUST_PHRASES
from topdown.shell import setup_health as health
from topdown.shell.trust import write_trust

CONFIG = "require_tier_tags = false\n"


class SetupHealthWordingTests(GitRepoCase):
    def _commit_config(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.commit_all()

    def test_trust_point_in_another_worktree_says_so(self) -> None:
        self._commit_config()
        write_trust(self.root)  # untracked here: only this checkout's backup ref holds it
        worktree = self.tmp / "wt"
        self.git("worktree", "add", "-q", str(worktree), "-b", "feat")
        problems = health.setup_health(worktree).problems
        self.assertIn(health.TRUST_OTHER_WORKTREE, problems)
        self.assertNotIn(health.NO_TRUST_NO_REMOTE, problems)

    def test_two_remotes_without_origin_are_named(self) -> None:
        self._commit_config()
        alpha = self.tmp / "alpha.git"
        self.git("init", "-q", "--bare", str(alpha), cwd=self.tmp)
        self.git("remote", "add", "alpha", str(alpha))
        self.git("push", "-q", "alpha", "HEAD:main")
        self.git("fetch", "-q", "alpha")
        self.git("remote", "add", "beta", str(alpha))
        problems = health.setup_health(self.root).problems
        self.assertIn(health.NO_TRUST_NO_ORIGIN, problems)
        self.assertNotIn(health.NO_TRUST_NO_REMOTE, problems)

    def test_no_remote_and_no_trust_point_keeps_its_wording(self) -> None:
        self._commit_config()
        problems = health.setup_health(self.root).problems
        self.assertIn(health.NO_TRUST_NO_REMOTE, problems)

    def test_origin_without_a_fetched_default_branch_is_named(self) -> None:
        self._commit_config()
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", str(origin), cwd=self.tmp)
        self.git("remote", "add", "origin", str(origin))  # nothing pushed or fetched
        problems = health.setup_health(self.root).problems
        self.assertIn(health.NO_TRUST_ORIGIN_NO_BRANCH, problems)
        self.assertNotIn(health.NO_TRUST_NO_REMOTE, problems)

    def test_the_origin_line_names_its_fix_without_banned_phrases(self) -> None:
        text = health.NO_TRUST_ORIGIN_NO_BRANCH.lower()
        self.assertIn("main or master", text)
        for phrase in BANNED_TRUST_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)
