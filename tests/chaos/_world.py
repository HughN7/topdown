"""Helpers for the chaos suite: real temp git repos, a fake `git` shim, and the judge.

The rule under test: when the environment breaks, every Topdown command prints a named line or
blocks. It never exits 0 with nothing to say while the tree holds a new block finding, and it
never prints a traceback.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FINDING_ID = "CANON-05"
CONFIG = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
BAD = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
COMMAND_TIMEOUT_SECONDS = 120
# The harness kills the edit hook after this many seconds (harness_hooks.py), a kill that reads
# as a pass to the agent, so a hook that needs longer is itself a silent pass.
HOOK_BUDGET_SECONDS = 15
# A notice wording that counts as "named" when a command exits 0 without showing the finding.
NOTICE = re.compile(
    r"could not|cannot|can't|unable|failed|unavailable|not found|unhealthy|skipp|no git|"
    r"git |not a git|unreadable|read-only|permission|error|warning|notice|unsupported",
    re.IGNORECASE,
)

SHIM_SOURCE = """#!{python}
import os, subprocess, sys, time
real = {real!r}
args = sys.argv[1:]
words = []
skip = False
for arg in args:
    if skip:
        skip = False
        continue
    if arg in ("-c", "-C"):
        skip = True
        continue
    words.append(arg)
sub = words[0] if words else ""
batch = "--batch" in words or "--batch-check" in words
name = sub + (" --batch" if batch else "")
fail_on = [item for item in os.environ.get("CHAOS_GIT_FAIL", "").split(",") if item]
mode = os.environ.get("CHAOS_GIT_MODE", "")
mutate = os.environ.get("CHAOS_MUTATE", "")
marker = os.environ.get("CHAOS_MARKER", "")
if mutate and marker and not os.path.exists(marker):
    open(marker, "w").close()
    path, _, body = mutate.partition("=")
    if body == "<delete>":
        os.remove(path)
    else:
        open(path, "w").write(body.replace("|N|", chr(10)))
if mode == "hang":
    time.sleep(float(os.environ.get("CHAOS_GIT_HANG", "60")))
if mode == "garbage":
    sys.stdout.write("\\x00\\xff\\xfe not git output \\x1b[31m\\n")
    sys.stdout.flush()
    sys.exit(0)
if name in fail_on or sub in fail_on or "all" in fail_on:
    sys.stderr.write("fatal: chaos shim refuses " + name + "\\n")
    sys.exit(int(os.environ.get("CHAOS_GIT_CODE", "128")))
os.execv(real, [real] + args)
"""


@dataclass(frozen=True)
class Result:
    argv: tuple[str, ...]
    code: int | None
    out: str
    err: str
    seconds: float

    @property
    def text(self) -> str:
        return self.out + self.err

    @property
    def timed_out(self) -> bool:
        return self.code is None


def real_git() -> str:
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(folder) / "git"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("git is not installed")


def git(cwd: Path, *args: str) -> str:
    identity = ("-c", "user.name=chaos", "-c", "user.email=chaos@example.com")
    proc = subprocess.run(
        [real_git(), *identity, *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.stdout.strip()


def make_repo(root: Path) -> tuple[Path, str]:
    """A real repo: a clean commit, then an uncommitted edit that adds a new block finding."""
    repo = (root / "repo").resolve()
    repo.mkdir()
    os.environ["GIT_CEILING_DIRECTORIES"] = str(Path(tempfile.gettempdir()).resolve())
    git(repo, "init", "-q", "-b", "main")
    (repo / "topdown.toml").write_text(CONFIG, encoding="utf-8")
    (repo / "a.py").write_text(CLEAN, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "a.py").write_text(BAD, encoding="utf-8")
    return repo, base


def install_shim(root: Path) -> Path:
    """A folder holding a fake `git` that delegates to the real one unless told to misbehave."""
    folder = root / "shim"
    folder.mkdir(exist_ok=True)
    script = folder / "git"
    script.write_text(SHIM_SOURCE.format(python=sys.executable, real=real_git()), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return folder


def shim_env(shim: Path, **chaos: str) -> dict[str, str]:
    path = str(shim) + os.pathsep + os.environ.get("PATH", "")
    return {"PATH": path, **{key: value for key, value in chaos.items()}}


def no_git_env(root: Path) -> dict[str, str]:
    """A PATH with no `git` on it at all (an empty folder)."""
    empty = root / "empty-path"
    empty.mkdir(exist_ok=True)
    return {"PATH": str(empty)}


def _child_env(extra: dict[str, str]) -> dict[str, str]:
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
    env.update(extra)
    return env


def run(
    argv: list[str],
    repo: Path,
    *,
    body: dict[str, object] | None = None,
    env: dict[str, str] | None = None,
    timeout: float = COMMAND_TIMEOUT_SECONDS,
) -> Result:
    import time

    started = time.monotonic()
    command = [sys.executable, "-m", "topdown", *argv]
    stdin = json.dumps(body) if body is not None else ""
    try:
        proc = subprocess.run(
            command,
            cwd=str(repo),
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_child_env(env or {}),
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else ""
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else ""
        return Result(tuple(argv), None, out or "", err or "", time.monotonic() - started)
    return Result(
        tuple(argv), proc.returncode, proc.stdout, proc.stderr, time.monotonic() - started
    )


def edit_body(repo: Path) -> dict[str, object]:
    return {"tool_input": {"file_path": str(repo / "a.py")}, "hookEventName": "PostToolUse"}


def stop_body(repo: Path) -> dict[str, object]:
    return {"hook_event_name": "Stop", "cwd": str(repo)}


def run_edit(repo: Path, env: dict[str, str] | None = None, timeout: float = 120) -> Result:
    return run(["hook"], repo, body=edit_body(repo), env=env, timeout=timeout)


def run_stop(repo: Path, env: dict[str, str] | None = None, timeout: float = 120) -> Result:
    return run(["hook", "--event", "stop"], repo, body=stop_body(repo), env=env, timeout=timeout)


def run_check(repo: Path, env: dict[str, str] | None = None, timeout: float = 120) -> Result:
    return run(["check", "."], repo, env=env, timeout=timeout)


def run_audit(repo: Path, base: str, env: dict[str, str] | None = None) -> Result:
    return run(["audit", "--since", base], repo, env=env)


def verdict_problems(result: Result) -> list[str]:
    """Why this result breaks the rule (empty when it holds): hang, traceback, or silent pass."""
    label = " ".join(result.argv)
    if result.timed_out:
        return [f"{label}: still running after {result.seconds:.0f}s (a hang)"]
    problems = []
    if "Traceback (most recent call last)" in result.text:
        problems.append(f"{label}: printed a traceback:\n{result.text[-800:]}")
    if result.code == 0 and FINDING_ID not in result.text and not NOTICE.search(result.text):
        problems.append(
            f"{label}: silent pass (exit 0, no finding, no named notice): {result.text!r}"
        )
    return problems


def all_problems(results: list[Result]) -> list[str]:
    return [problem for result in results for problem in verdict_problems(result)]
