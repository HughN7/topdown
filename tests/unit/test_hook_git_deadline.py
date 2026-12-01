"""A silent git must never run a hook past the harness kill: shared deadline, named, fail closed."""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from topdown.shell import git, git_deadline
from topdown.shell.git_blobs import _batch_read
from topdown.shell.harness_hooks import merge_antigravity_hooks
from topdown.shell.stop_check import run_stop_check

SHIM = """#!/bin/sh
case " {hang} " in
  *" $1 "*) exec sleep 4 ;;
esac
exec {real} "$@"
"""
FAST_WALL_SECONDS = 0.6


def _install_git(folder: Path, hang: str) -> None:
    script = folder / "git"
    script.write_text(SHIM.format(hang=hang, real=shutil.which("git")), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


class _SilentGitCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.shims = self.root / "shims"
        self.shims.mkdir()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.enterContext(
            mock.patch.object(git_deadline, "HOOK_WALL_CLOCK_SECONDS", FAST_WALL_SECONDS)
        )
        path = f"{self.shims}{os.pathsep}{os.environ['PATH']}"
        self.enterContext(mock.patch.dict(os.environ, {"PATH": path}))
        git_deadline.clear_git_stall()
        self.addCleanup(git_deadline.clear_git_stall)

    def init_repo(self) -> None:
        for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
            subprocess.run(["git", *args], cwd=self.repo, check=True)
        (self.repo / "a.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "base"], cwd=self.repo, check=True)
        (self.repo / "a.py").write_text("x = 2\n", encoding="utf-8")


class GitCallBudgetTests(_SilentGitCase):
    def test_a_hook_git_call_returns_inside_the_wall_clock(self) -> None:
        _install_git(self.shims, "rev-parse")
        started = time.monotonic()
        with git_deadline.hook_git_deadline():
            outcome = git.run_git(self.repo, ("rev-parse", "--show-toplevel"))
            stalled = git_deadline.git_stalled()
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(outcome, (None, 1))
        self.assertTrue(stalled)

    def test_the_batched_blob_read_returns_inside_the_wall_clock(self) -> None:
        _install_git(self.shims, "cat-file")
        started = time.monotonic()
        with git_deadline.hook_git_deadline():
            found = _batch_read(self.repo, "HEAD", ["a.py"])
            stalled = git_deadline.git_stalled()
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(found, {})
        self.assertTrue(stalled)

    def test_a_spent_hook_clock_does_not_start_git(self) -> None:
        with git_deadline.hook_git_deadline():
            later = time.monotonic() + 99
            with mock.patch.object(git_deadline, "monotonic", return_value=later):
                with mock.patch.object(git.subprocess, "run") as run:
                    outcome = git.run_git(self.repo, ("status",))
        run.assert_not_called()
        self.assertEqual(outcome, (None, 1))

    def test_outside_a_hook_the_long_timeout_stays(self) -> None:
        completed = subprocess.CompletedProcess(["git"], 0, b"", b"")
        with mock.patch.object(git.subprocess, "run", return_value=completed) as run:
            git.run_git(self.repo, ("status",))
        self.assertEqual(run.call_args.kwargs["timeout"], git_deadline.GIT_TIMEOUT_SECONDS)

    def test_a_hook_git_call_gets_less_than_the_wall_clock(self) -> None:
        completed = subprocess.CompletedProcess(["git"], 0, b"", b"")
        with git_deadline.hook_git_deadline():
            with mock.patch.object(git.subprocess, "run", return_value=completed) as run:
                git.run_git(self.repo, ("status",))
        self.assertLessEqual(run.call_args.kwargs["timeout"], FAST_WALL_SECONDS)


class HarnessBudgetTests(unittest.TestCase):
    def test_the_wall_clock_leaves_time_to_print_before_the_harness_kill(self) -> None:
        self.assertEqual(
            git_deadline.HARNESS_HOOK_TIMEOUT_SECONDS,
            git_deadline.HOOK_WALL_CLOCK_SECONDS + git_deadline.HOOK_PRINT_MARGIN_SECONDS,
        )
        entry = merge_antigravity_hooks({}, uninstall=False)["topdown-guard"]  # type: ignore[index]
        timeout = entry["PostToolUse"][0]["hooks"][0]["timeout"]  # type: ignore[index]
        self.assertEqual(timeout, git_deadline.HARNESS_HOOK_TIMEOUT_SECONDS)


class SilentGitNamingTests(_SilentGitCase):
    def test_the_head_blob_is_an_error_naming_the_stall_not_a_non_repo(self) -> None:
        _install_git(self.shims, "rev-parse")
        with git_deadline.hook_git_deadline():
            blob = git.head_blob(self.repo / "a.py")
        self.assertEqual(blob.status, "error")
        self.assertIn("git did not respond within", git_deadline.git_stall_text())


class StopFailsClosedTests(_SilentGitCase):
    def run_stop(self, *, active: bool = False) -> tuple[int, str, str]:
        payload = json.dumps({"cwd": str(self.repo), "stop_hook_active": active})
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_stop_check(payload)
        return code, out.getvalue(), err.getvalue()

    def test_a_silent_git_root_blocks_and_names_the_cause(self) -> None:
        _install_git(self.shims, "rev-parse")
        code, out, err = self.run_stop()
        self.assertEqual(code, 2, out + err)
        self.assertIn("git did not respond within", err)
        self.assertNotIn("not a git repository", out + err)

    def test_silent_status_after_a_good_root_blocks_and_names_the_cause(self) -> None:
        self.init_repo()
        _install_git(self.shims, "status diff ls-files")
        code, out, err = self.run_stop()
        self.assertEqual(code, 2, out + err)
        self.assertIn("git did not respond within", err)

    def test_after_an_ignored_block_it_only_says_so(self) -> None:
        _install_git(self.shims, "rev-parse")
        code, out, err = self.run_stop(active=True)
        self.assertEqual(code, 0, out + err)
        self.assertIn("git did not respond within", out)


if __name__ == "__main__":
    unittest.main()
