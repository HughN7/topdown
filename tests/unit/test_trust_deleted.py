"""A deleted trust point is found in git and blocks Stop; any single remote is a base (F5, F6)."""

from __future__ import annotations

import itertools
import shutil

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.stop_report import StopState, bypass_lines
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
DELETED = (
    "Topdown: .topdown/trust.toml was deleted; a human must run topdown trust "
    "to approve the current state."
)
NO_TRUST = "Topdown: no trust point and no remote; a human must run topdown trust once."
TRUST_REF = "refs/topdown/trust"


class TrustDeletedTests(GitRepoCase):
    def _start(self, *, trust: bool = True) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        if trust:
            write_trust(self.root)

    def test_trust_is_backed_up_in_a_git_ref(self) -> None:
        self._start()
        self.assertTrue(self.git("rev-parse", "--verify", TRUST_REF))
        stored = self.git("cat-file", "-p", TRUST_REF)
        self.assertEqual(stored.strip(), (self.root / TRUST_DIR / TRUST_NAME).read_text().strip())

    def test_deleted_trust_dir_blocks_stop(self) -> None:
        self._start()
        self.write("a.py", NESTED)
        self.commit_all("bad")
        shutil.rmtree(self.root / TRUST_DIR)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(DELETED, result.stderr)
        self.assertEqual(self.stop().returncode, 2)  # not only once

    def test_deleted_trust_found_in_history_without_the_ref(self) -> None:
        self._start()
        self.commit_all("trust committed")
        self.git("update-ref", "-d", TRUST_REF)
        shutil.rmtree(self.root / TRUST_DIR)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(DELETED, result.stderr)

    def test_no_trust_and_no_remote_blocks(self) -> None:
        self._start(trust=False)
        self.write("a.py", NESTED)
        self.commit_all("bad")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(NO_TRUST, result.stderr)

    def test_loop_guard_passes_with_the_notice(self) -> None:
        self._start(trust=False)
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("no trust point and no remote", result.stdout)

    def test_remote_not_named_origin_is_the_base(self) -> None:
        self._start(trust=False)
        self.make_remote()
        self.git("remote", "rename", "origin", "upstream")
        self.write("a.py", NESTED)
        self.commit_all("wip")
        self.assertEqual(self.stop().returncode, 2)
        self.git("push", "-q", "upstream", "HEAD:main")
        self.assertEqual(self.stop().returncode, 0)

    def test_locked_configs_is_not_an_override(self) -> None:
        state = StopState("remote:origin/main:abc", "")
        lines = bypass_lines(state, state, {"TOPDOWN_LOCK_CONFIGS": "1"})
        self.assertEqual(lines, [])

    def test_head_head_is_said_once(self) -> None:
        lines = bypass_lines(None, StopState("head:HEAD:HEAD", ""), {})
        self.assertEqual(lines, ["Topdown: comparing against HEAD; trust point none."])


class BaseTrustGridTests(GitRepoCase):
    """Every {remote} x {trust file} x {trust in git} x {state file}: a committed bad file never
    lets Stop exit 0 silently."""

    def _cell(self, remote: str, trust_file: str, in_git: bool, state: str) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        if remote != "none":
            self.make_remote()
            if remote == "other":
                self.git("remote", "rename", "origin", "upstream")
        self.assertEqual(self.stop().returncode, 0)  # a clean first stop writes the state file
        self.write("a.py", NESTED)
        self.commit_all("bad")
        trust_path = self.root / TRUST_DIR / TRUST_NAME
        if trust_file == "tampered":
            text = trust_path.read_text(encoding="utf-8")
            trust_path.write_text(text.replace("false", "true"), encoding="utf-8")
        elif trust_file == "missing":
            trust_path.unlink()
        if not in_git:
            self.git("update-ref", "-d", TRUST_REF)
        if state == "deleted":
            (self.root / TRUST_DIR / "stop-state.json").unlink(missing_ok=True)

    def test_no_silent_exit_zero(self) -> None:
        cells = itertools.product(
            ("none", "origin", "other"),
            ("valid", "tampered", "missing"),
            (True, False),
            ("present", "deleted"),
        )
        for remote, trust_file, in_git, state in cells:
            with self.subTest(remote=remote, trust=trust_file, in_git=in_git, state=state):
                self.setUp()
                self._cell(remote, trust_file, in_git, state)
                result = self.stop()
                named = result.stderr + result.stdout
                bad = result.returncode == 0 and "nested-ternary" not in named
                self.assertFalse(bad, named)
                self.assertEqual(result.returncode, 2, named)
