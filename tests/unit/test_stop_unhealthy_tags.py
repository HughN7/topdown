"""Stop with no remote and no trust point judges under HEAD's explicit tag requirement (W11)."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase

REQUIRED = "[thresholds]\nrequire_tier_tags = true\n"
UNTAGGED = "def entry():\n    return helper()\n\n\ndef helper():\n    return 1\n"
MISSING = "missing a tier signpost"


class UnhealthyStopKeepsHeadTagRequirementTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", REQUIRED)
        self.write("a.py", UNTAGGED)
        self.commit_all()

    def _stop(self):  # noqa: ANN202 - subprocess result
        return self.stop()

    def test_head_requirement_blocks_with_config_untouched(self) -> None:
        self._start()
        result = self._stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(MISSING, result.stderr)

    def test_true_to_false_on_disk_still_blocks(self) -> None:
        self._start()
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        result = self._stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(MISSING, result.stderr)

    def test_key_deleted_on_disk_still_blocks(self) -> None:
        self._start()
        self.write("topdown.toml", "[thresholds]\n")
        result = self._stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(MISSING, result.stderr)

    def test_file_deleted_on_disk_still_blocks(self) -> None:
        self._start()
        (self.root / "topdown.toml").unlink()
        result = self._stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(MISSING, result.stderr)
