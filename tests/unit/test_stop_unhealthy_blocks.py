"""Stop blocks when topdown.toml was removed after git history recorded it (W11)."""

from __future__ import annotations

import json

from tests.unit._gitrepo import GitRepoCase

LOOSE = '[rules]\n"CANON-03/arity" = "warn"\n'
REQUIRED = "[thresholds]\nrequire_tier_tags = true\n"
WIDE = (
    "def entry(one, two, three, four, five, six, seven, eight):\n"
    "    return one + two + three + four + five + six + seven + eight\n"
)
ARITY_BLOCK = "block a.py:1: [CANON-03/arity]"


class UnhealthyStopBlocksTests(GitRepoCase):
    def _start(self, head_config: str) -> None:
        self.write("topdown.toml", head_config)
        self.write("a.py", WIDE)
        self.commit_all()
        (self.root / "topdown.toml").unlink()

    def test_deleted_config_blocks_under_built_in_defaults(self) -> None:
        self._start(LOOSE)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(ARITY_BLOCK, result.stderr)

    def test_deleted_config_requiring_tags_blocks(self) -> None:
        self._start(REQUIRED)
        self.assertEqual(self.stop().returncode, 2)

    def test_deleted_config_with_empty_head_blocks(self) -> None:
        self._start("")
        self.assertEqual(self.stop().returncode, 2)

    def test_repeated_stop_only_reports(self) -> None:
        self._start(LOOSE)
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("unhealthy", json.loads(result.stdout)["systemMessage"])
