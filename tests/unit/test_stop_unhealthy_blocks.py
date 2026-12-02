"""Stop with no remote and no trust point blocks under the built-in defaults (W11)."""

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

    def test_head_loosening_a_rule_does_not_loosen_stop(self) -> None:
        self._start(LOOSE)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(ARITY_BLOCK, result.stderr)

    def test_head_loosening_and_disk_loosening_still_lists_the_block(self) -> None:
        self._start(LOOSE)
        self.write("topdown.toml", '[rules]\n"CANON-03/arity" = "off"\n')
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(ARITY_BLOCK, result.stderr)

    def test_head_requiring_tags_blocks_with_config_untouched(self) -> None:
        self._start(REQUIRED)
        self.assertEqual(self.stop().returncode, 2)

    def test_head_requiring_tags_blocks_when_disk_turns_them_off(self) -> None:
        self._start(REQUIRED)
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        self.assertEqual(self.stop().returncode, 2)

    def test_head_requiring_tags_blocks_when_disk_config_is_deleted(self) -> None:
        self._start(REQUIRED)
        (self.root / "topdown.toml").unlink()
        self.assertEqual(self.stop().returncode, 2)

    def test_clean_head_equal_to_defaults_blocks(self) -> None:
        self._start("")
        self.assertEqual(self.stop().returncode, 2)

    def test_repeated_stop_only_reports(self) -> None:
        self._start(LOOSE)
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("unhealthy", json.loads(result.stdout)["systemMessage"])
