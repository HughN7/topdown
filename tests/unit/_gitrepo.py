"""Shared temp git repository fixture for unit tests (Wave 8 E.3).

Every repo lives under a temp dir with `GIT_CEILING_DIRECTORIES` pinned to the system temp dir,
so no enclosing checkout is ever touched. Identity is set locally in each temp repo.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.shell.hook import run_hook_payload

REPO_ROOT = Path(__file__).resolve().parents[2]


class GitRepoCase(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        # Why: production roots are resolved (macOS tempdirs live under a /var symlink).
        self.tmp = Path(temp_dir.name).resolve()
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "conformance")
        self.git("config", "user.email", "conformance@example.com")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        proc = subprocess.run(
            ["git", *GIT_IDENTITY, *args],
            cwd=str(cwd or self.root),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return proc.stdout.strip()

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def commit_all(self, message: str = "base") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def make_remote(self, branch: str = "main", set_head: bool = True) -> Path:
        remote = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(remote), cwd=self.tmp)
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "origin", f"HEAD:{branch}")
        self.git("fetch", "-q", "origin")
        if set_head:
            self.git("remote", "set-head", "origin", branch)
        return remote

    def hook(self, target: Path) -> tuple[int, str, str]:
        payload = {"tool_input": {"file_path": str(target)}, "hookEventName": "PostToolUse"}
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_hook_payload(json.dumps(payload))
        return code, out.getvalue(), err.getvalue()

    def stop(
        self, extra_env: dict[str, str] | None = None, **payload: object
    ) -> subprocess.CompletedProcess[str]:
        body = json.dumps({"hook_event_name": "Stop", "cwd": str(self.root), **payload})
        env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "PYTHONIOENCODING": "utf-8",
            **(extra_env or {}),
        }
        return subprocess.run(
            [sys.executable, "-m", "topdown", "hook", "--event", "stop"],
            cwd=str(self.root),
            input=body,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
