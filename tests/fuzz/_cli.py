"""Run the real `python -m topdown` as a subprocess inside a temp git repo (fuzz helpers)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.fuzz._seeds import REPO_ROOT

DOCUMENTED_EXIT_CODES = frozenset({0, 1, 2})
BLOCKING_SOURCE = "def total(value: int) -> int:\n    return (1 if value else 2) if value else 3\n"
CLEAN_SOURCE = "def total(value: int) -> int:\n    return value\n"
BASE_CONFIG = "require_tier_tags = false\n"


class TempRepo:
    """A temp git repo with a config and one source file; `run` calls the real CLI in it."""

    def __init__(self, source: str = BLOCKING_SOURCE, config: str | bytes = BASE_CONFIG) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.write("topdown.toml", config)
        self.write("a.py", source)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *args], cwd=self.root, check=False, capture_output=True
        )

    def write(self, rel_path: str, content: str | bytes) -> None:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
            return
        target.write_text(content, encoding="utf-8")

    def run(
        self, args: list[str], stdin: str = "", timeout: float = 60.0
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT),
            "GIT_CEILING_DIRECTORIES": str(self.root.parent),
        }
        return subprocess.run(
            [sys.executable, "-m", "topdown", *args],
            cwd=self.root,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
            timeout=timeout,
        )

    def close(self) -> None:
        self._temp.cleanup()
