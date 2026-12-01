"""An unhealthy setup judges edits against the trust commit, never against the agent HEAD."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase
from topdown.shell import runner
from topdown.shell.hook_basis import HookBasis, basis_for
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"


class TrustBaseFallbackTests(GitRepoCase):
    def _trusted_then_config_removed(self) -> str:
        self.write("topdown.toml", T)
        self.write("a.py", NESTED)
        trusted = self.commit_all()
        write_trust(self.root)
        self.write("topdown.toml", T + "# later\n")
        self.commit_all("loosen")
        (self.root / "topdown.toml").unlink()  # removed config: the setup is unhealthy
        return trusted

    def _basis(self) -> HookBasis:
        disk = runner.load_effective_config(self.root, None)[0]
        return basis_for(self.root / "a.py", disk)

    def test_basis_names_the_trust_commit(self) -> None:
        trusted = self._trusted_then_config_removed()
        basis = self._basis()
        self.assertEqual((basis.base.source, basis.base.ref), ("trust", trusted))

    def test_a_finding_present_at_the_trust_commit_is_not_new(self) -> None:
        self._trusted_then_config_removed()
        code, _, err = self.hook(self.write("a.py", NESTED + "\n\nEXTRA = 1\n"))
        self.assertEqual(code, 0)
        self.assertNotIn("CANON-05/nested-ternary", err)
