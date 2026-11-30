"""A deleted trust point is found in git and blocks Stop; any single remote is a base (F5, F6)."""

from __future__ import annotations

import io
import itertools
import os
import shutil
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import REPO_ROOT, GitRepoCase
from topdown.shell.stop_report import StopState, bypass_lines
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, run_trust, write_trust
from topdown.shell.trust_ref import trust_ref_for

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
DELETED = "trust point missing (it existed before)"
CONFIG_REMOVED = (
    "topdown.toml was removed (git shows it existed before); "
    "if it was committed, restore it with git checkout -- topdown.toml; "
    "otherwise a human runs topdown init --force (Claude Code asks for approval)"
)
NO_BACKUP = "trust file has no git backup for this checkout"
MISMATCH = "does not match its git backup"
NO_TRUST = "no remote and no trust point"
UNHEALTHY = "Topdown setup is unhealthy:"
FINDING = "a.py:2: [CANON-05/nested-ternary]"


def _drop_refs(root: Path) -> None:
    subprocess.run(["git", "update-ref", "-d", trust_ref_for(root)], cwd=root, check=False)


class TrustDeletedTests(GitRepoCase):
    def _start(self, *, trust: bool = True) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        if trust:
            write_trust(self.root)

    def _remote_named(self, name: str) -> None:
        remote = self.tmp / f"{name}.git"
        self.git("init", "-q", "--bare", str(remote), cwd=self.tmp)
        self.git("remote", "add", name, str(remote))
        self.git("push", "-q", name, "HEAD:main")
        self.git("fetch", "-q", name)

    def test_trust_is_backed_up_in_a_git_ref(self) -> None:
        self._start()
        ref = trust_ref_for(self.root)
        self.assertTrue(self.git("rev-parse", "--verify", ref))
        stored = self.git("cat-file", "-p", ref)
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
        _drop_refs(self.root)
        shutil.rmtree(self.root / TRUST_DIR)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(DELETED, result.stderr)

    def test_deleted_trust_and_config_still_block(self) -> None:  # I1
        self._start()
        self.write("a.py", NESTED)
        self.commit_all("bad")
        shutil.rmtree(self.root / TRUST_DIR)
        (self.root / "topdown.toml").unlink()
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(DELETED, result.stderr)
        self.assertIn(CONFIG_REMOVED, result.stderr)

    def test_no_trust_and_no_remote_blocks(self) -> None:
        self._start(trust=False)
        self.write("a.py", NESTED)
        self.commit_all("bad")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(NO_TRUST, result.stderr)

    def test_loop_guard_passes_with_the_notice_only(self) -> None:
        self._start(trust=False)
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn(NO_TRUST, result.stdout)
        self.assertNotIn("counts as reviewed", result.stdout)  # M2
        self.assertNotIn("comparing against", result.stdout)

    def test_remote_with_unrelated_history_and_no_trust_blocks(self) -> None:  # I3
        self._start(trust=False)
        other = self.tmp / "other"
        other.mkdir()
        self.git("init", "-q", "-b", "main", cwd=other)
        (other / "x.txt").write_text("x", encoding="utf-8")
        self.git("add", "-A", cwd=other)
        self.git("commit", "-q", "-m", "x", cwd=other)
        remote = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(remote), cwd=self.tmp)
        self.git("push", "-q", str(remote), "HEAD:main", cwd=other)
        self.git("remote", "add", "origin", str(remote))
        self.git("fetch", "-q", "origin")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("remote 'origin' shares no history with this branch", result.stderr)
        self.assertIn("no trust point", result.stderr)

    def test_remote_not_named_origin_is_the_base(self) -> None:
        self._start(trust=False)
        self.make_remote()
        self.git("remote", "rename", "origin", "upstream")
        self.write("a.py", NESTED)
        self.commit_all("wip")
        self.assertEqual(self.stop().returncode, 2)
        self.git("push", "-q", "upstream", "HEAD:main")
        self.assertEqual(self.stop().returncode, 0)

    def test_upstream_never_picks_a_different_remote(self) -> None:  # M3 (attack 4e)
        self._start()
        self.make_remote()
        self.git("remote", "rename", "origin", "o2")
        self.write("a.py", NESTED)
        self.commit_all("bad")
        self._remote_named("evil")
        self.git("branch", "-u", "evil/main")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(FINDING, result.stderr)

    def test_several_remotes_without_origin_are_no_remote(self) -> None:
        self._start(trust=False)
        self.make_remote()
        self.git("remote", "rename", "origin", "o2")
        self._remote_named("o3")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(NO_TRUST, result.stderr)

    def test_linked_worktree_has_its_own_backup(self) -> None:  # M5
        self._start()
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", str(wt))
        self.assertNotEqual(trust_ref_for(self.root), trust_ref_for(wt))
        self.root = wt
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(NO_TRUST, result.stderr)  # never "deleted": this tree had no trust file

    def test_backup_failure_is_a_warning_not_an_error(self) -> None:  # M1
        self.write("topdown.toml", T)
        self.commit_all()
        err = io.StringIO()
        with mock.patch("topdown.shell.trust.save_trust_ref", return_value="boom"):
            with redirect_stderr(err):
                code = run_trust(self.root)
        self.assertEqual(code, 0)
        self.assertIn("trust point recorded; backup ref not written: boom", err.getvalue())
        self.assertTrue((self.root / TRUST_DIR / TRUST_NAME).is_file())

    def test_locked_configs_is_not_an_override(self) -> None:
        state = StopState("remote:origin/main:abc", "")
        lines = bypass_lines(state, state, {"TOPDOWN_LOCK_CONFIGS": "1", "TOPDOWN_HOME": "x"})
        self.assertEqual(lines, [])

    def test_only_listed_variables_are_overrides(self) -> None:  # I4
        state = StopState("remote:origin/main:abc", "")
        env = {"TOPDOWN_FUTURE_SWITCH": "1"}
        self.assertEqual(bypass_lines(state, state, env), [])
        with mock.patch("topdown.shell.stop_report.LOOSENING_VARS", frozenset(env)):
            self.assertEqual(len(bypass_lines(state, state, env)), 1)

    def test_head_head_is_said_once(self) -> None:
        lines = bypass_lines(None, StopState("head:HEAD:HEAD", ""), {})
        self.assertEqual(lines, ["Topdown: comparing against HEAD; trust point none."])

    def test_a_base_with_no_label_is_never_printed_empty(self) -> None:  # M2
        lines = bypass_lines(None, StopState("trust::-", "c:h", True), {})
        self.assertNotIn("against ;", lines[0])
        self.assertIn("no base", lines[0])

    def test_fresh_repo_first_session_is_not_blocked(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.assertEqual(run_trust(self.root), 0)  # git init + topdown init: no commits yet
        self.assertEqual(self.stop().returncode, 0)

    def test_doctor_prints_the_same_problems(self) -> None:
        self._start(trust=False)
        proc = subprocess.run(
            [sys.executable, "-m", "topdown", "doctor"],
            cwd=self.root,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"},
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(NO_TRUST, proc.stdout)


def _problem_lines(stderr: str) -> list[str]:
    """The indented lines right after the unhealthy header, as an exact list."""
    lines = stderr.splitlines()
    if UNHEALTHY not in lines:
        return []
    found: list[str] = []
    for line in lines[lines.index(UNHEALTHY) + 1 :]:
        if not line.startswith("  "):
            break
        found.append(line.strip())
    return found


REMOTES = ("none", "origin_shared", "origin_unrelated", "single_other", "two_other")
TRUSTS = ("valid_backup", "file_only", "backup_only", "tampered", "none")


def _expected_problems(remote: str, trust: str, before: bool, config: bool) -> list[str] | None:
    """The problem lines of a setup by the written rules; None when it is not judged at all."""
    backup = trust in ("valid_backup", "backup_only", "tampered")
    set_up = before or backup
    if not config and not set_up:
        return None
    usable = remote in ("origin_shared", "single_other") or trust == "valid_backup"
    lines: list[str] = []
    if not usable:
        if remote == "origin_unrelated":
            lines.append("remote 'origin' shares no history with this branch")
        lines.append(
            {
                "file_only": NO_BACKUP,
                "backup_only": DELETED,
                "tampered": "trust file is invalid or was changed by hand",
                "none": "no trust point" if remote == "origin_unrelated" else NO_TRUST,
            }[trust]
        )
    if not config:
        lines.append(CONFIG_REMOVED)
    return lines


class NormalLifeTests(GitRepoCase):
    """A clean tree is never blocked for a normal git move: rename, clone, worktree, branch."""

    def _trusted_and_committed(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        self.git("add", ".topdown/trust.toml")
        self.git("commit", "-q", "-m", "trust")

    def test_renamed_project_folder(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)  # not committed: only the backup ref knows it
        moved = self.tmp / "moved"
        self.root.rename(moved)
        self.root = moved
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(UNHEALTHY, result.stderr + result.stdout)

    def test_shallow_single_branch_clone_of_a_non_default_branch(self) -> None:
        self._trusted_and_committed()
        remote = self.make_remote()
        self.git("checkout", "-q", "-b", "feat")
        self.write("b.py", CLEAN)
        self.commit_all("feat")
        self.git("push", "-q", "origin", "feat")
        clone = self.tmp / "clone"
        self.git(
            "clone",
            "-q",
            "--depth",
            "1",
            "--branch",
            "feat",
            remote.as_uri(),
            str(clone),
            cwd=self.tmp,
        )
        self.root = clone
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_new_linked_worktree_with_trust_committed(self) -> None:
        self._trusted_and_committed()
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", str(wt))
        self.root = wt
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_switching_to_a_branch_with_an_older_committed_trust(self) -> None:
        self._trusted_and_committed()
        self.git("branch", "side")
        self.write("b.py", CLEAN)
        self.commit_all("b")
        write_trust(self.root)
        self.git("add", ".topdown/trust.toml")
        self.git("commit", "-q", "-m", "retrust")
        self.assertEqual(self.stop().returncode, 0)
        self.git("checkout", "-q", "side")
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_file_without_any_backup_never_says_mismatch(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        _drop_refs(self.root)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(NO_BACKUP, result.stderr)
        self.assertNotIn(MISMATCH, result.stderr)

    def test_loop_guard_keeps_the_doctor_line(self) -> None:  # m4
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("topdown doctor", result.stdout)

    def test_unhealthy_stop_still_prints_config_errors(self) -> None:  # m4
        self.write("topdown.toml", "this is = = not toml\n")
        self.write("a.py", CLEAN)
        self.commit_all()
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(UNHEALTHY, result.stderr)
        self.assertIn("project config must parse", result.stderr)


class SetupHealthTableTests(GitRepoCase):
    """Every setup: the exit code, the bad file's path and the exact problem lines."""

    def _remote(self, kind: str) -> None:
        if kind == "none":
            return
        if kind == "origin_unrelated":
            other = self.tmp / "other"
            other.mkdir()
            self.git("init", "-q", "-b", "main", cwd=other)
            (other / "x.txt").write_text("x", encoding="utf-8")
            self.git("add", "-A", cwd=other)
            self.git("commit", "-q", "-m", "x", cwd=other)
            remote = self.tmp / "remote.git"
            self.git("init", "-q", "--bare", str(remote), cwd=self.tmp)
            self.git("push", "-q", str(remote), "HEAD:main", cwd=other)
            self.git("remote", "add", "origin", str(remote))
            self.git("fetch", "-q", "origin")
            self.git("remote", "set-head", "origin", "main")
            return
        self.make_remote()
        if kind != "origin_shared":
            self.git("remote", "rename", "origin", "upstream")
        if kind == "two_other":
            second = self.tmp / "second.git"
            self.git("init", "-q", "--bare", str(second), cwd=self.tmp)
            self.git("remote", "add", "second", str(second))
            self.git("push", "-q", "second", "HEAD:main")
            self.git("fetch", "-q", "second")

    def _cell(self, remote: str, trust: str, before: bool, config: bool) -> None:
        self.write("a.py", CLEAN)
        self.write("topdown.toml", T)
        self.git("add", *(["a.py", "topdown.toml"] if before else ["a.py"]))
        self.git("commit", "-q", "-m", "base")
        if trust != "none":
            write_trust(self.root)
        self._remote(remote)
        trust_path = self.root / TRUST_DIR / TRUST_NAME
        if trust == "file_only":
            _drop_refs(self.root)
        elif trust == "backup_only":
            trust_path.unlink()
        elif trust == "tampered":
            text = trust_path.read_text(encoding="utf-8")
            trust_path.write_text(text.replace("false", "true"), encoding="utf-8")
        self.write("a.py", NESTED)
        self.git("add", "a.py")  # explicit path: never sweep .topdown into the bad commit
        self.git("commit", "-q", "-m", "bad")
        if not config:
            (self.root / "topdown.toml").unlink()

    def test_every_setup(self) -> None:
        cells = itertools.product(REMOTES, TRUSTS, (True, False), (True, False))
        for remote, trust, before, config in cells:
            with self.subTest(remote=remote, trust=trust, before=before, config=config):
                self.setUp()
                self._cell(remote, trust, before, config)
                result = self.stop()
                named = result.stderr + result.stdout
                expected = _expected_problems(remote, trust, before, config)
                if expected is None:  # never set up here: no health verdict at all
                    self.assertNotIn(UNHEALTHY, named)
                    continue
                self.assertEqual(result.returncode, 2, named)
                if config:  # no config on disk and no approved copy: ungoverned (known gap)
                    self.assertIn("a.py:2", result.stderr)
                self.assertEqual(UNHEALTHY in result.stderr, bool(expected), named)
                self.assertEqual(_problem_lines(result.stderr), expected, named)
