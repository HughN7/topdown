"""Setup-health wording: local-only and remote repos are healthy; only removed config blocks."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase
from tests.unit._phrases import BANNED_TRUST_PHRASES
from topdown.shell import setup_health as health

CONFIG = "require_tier_tags = false\n"


class SetupHealthWordingTests(GitRepoCase):
    def _commit_config(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.commit_all()

    def test_local_only_repo_with_config_is_healthy_using_head(self) -> None:
        self._commit_config()
        result = health.setup_health(self.root)
        self.assertTrue(result.ok)
        self.assertEqual(result.base.source, "head")
        self.assertEqual(result.base.ref, "HEAD")

    def test_remote_repo_with_config_is_healthy_using_remote(self) -> None:
        self._commit_config()
        self.make_remote()
        result = health.setup_health(self.root)
        self.assertTrue(result.ok)
        self.assertEqual(result.base.source, "remote")

    def test_repo_that_never_had_config_is_healthy(self) -> None:
        self.write("a.py", "X = 1\n")
        self.commit_all()
        self.assertTrue(health.setup_health(self.root).ok)

    def test_deleted_config_is_unhealthy_with_config_removed_message(self) -> None:
        self._commit_config()
        (self.root / "topdown.toml").unlink()
        result = health.setup_health(self.root)
        self.assertFalse(result.ok)
        self.assertEqual(result.problems, (health.CONFIG_REMOVED,))

    def test_config_removed_wording_has_no_banned_trust_phrases(self) -> None:
        text = health.CONFIG_REMOVED.lower()
        for phrase in BANNED_TRUST_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)
