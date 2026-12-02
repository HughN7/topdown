"""An agent's edit to `[paths] test_globs` must not change which findings the hooks call new."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import parse
from topdown.shell import runner
from topdown.shell.hook_basis import basis_for
from topdown.shell.hook_judge import judge_target

TOML = "require_tier_tags = false\n"
SOURCE = "describe('a', () => {\n  it('x', () => {\n" + "    w();\n" * 160 + "  });\n});\n"


class TestGlobsEditTests(GitRepoCase):
    def _verdict(self, toml: str) -> tuple[int, int, int]:
        self.write("topdown.toml", toml)
        target = self.root / "src/big.ts"
        disk = runner.load_effective_config(target.parent, None)[0]
        basis = basis_for(target, disk)
        verdict = judge_target(target, parse(SOURCE, basis.rel_current), basis).verdict
        return len(verdict.blocking), len(verdict.context), verdict.preexisting

    def test_flipping_test_globs_on_disk_adds_no_new_finding(self) -> None:
        self.write("topdown.toml", TOML)
        self.write("src/big.ts", SOURCE)
        self.commit_all()
        before = self._verdict(TOML)
        for globs in ('test_globs = ["src/big.ts"]', 'not_test_globs = ["src/big.ts"]'):
            with self.subTest(globs):
                after = self._verdict(TOML + f"[paths]\n{globs}\n")
                self.assertEqual(after[:2], (0, 0))
                self.assertEqual(before[:2], (0, 0))
                self.assertGreater(before[2], 0)  # the finding is real, only pre-existing
