"""Real temp repos for the grid: one template per (remote, head), copied once per cell."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.grid._axes import Cell
from topdown.shell.stop_report import current_state, write_state

CONFIG = "require_tier_tags = false\n"
LOOSENED = CONFIG + '[rules]\n"CANON-05" = "off"\n'
BROKEN = "[[[ not toml\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
CLEAN_2 = "def f(a: int) -> int:\n    return a + 1\n"
BAD = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"


def pin_environment() -> None:
    """Keep every git call inside the temp dirs (macOS tempdirs live under a symlink)."""
    os.environ["GIT_CEILING_DIRECTORIES"] = str(Path(tempfile.gettempdir()).resolve())


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *GIT_IDENTITY, *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.stdout.strip()


def _write(root: Path, rel: str, text: str) -> None:
    (root / rel).write_text(text, encoding="utf-8")


def _commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def _attach_remote(repo: Path, tmp: Path, cell: Cell) -> None:
    """Add the remote the cell asks for; "shared" pushes the current HEAD (the remote tip)."""
    if cell.remote == "none":
        return
    name = "upstream" if cell.remote == "other_named" else "origin"
    remote = tmp / "remote.git"
    git(tmp, "init", "-q", "--bare", str(remote))
    if cell.remote == "origin_unrelated" or cell.head == "unborn":
        other = tmp / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        _write(other, "x.txt", "x")
        _commit(other, "x")
        git(other, "push", "-q", str(remote), "HEAD:main")
        git(repo, "remote", "add", name, str(remote))
        git(repo, "fetch", "-q", name)
        return
    git(repo, "remote", "add", name, str(remote))
    git(repo, "push", "-q", name, "HEAD:main")
    git(repo, "fetch", "-q", name)
    git(repo, "remote", "set-head", name, "main")


def build_template(template: Path, cell: Cell) -> None:
    """The repo for one (remote, head): history and remote, nothing else."""
    template.mkdir(parents=True)
    repo = template / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    _write(repo, "topdown.toml", CONFIG)
    if cell.head == "unborn":
        _write(repo, "a.py", BAD)
    else:
        _write(repo, "a.py", CLEAN)
        _commit(repo, "old")
        _write(repo, "a.py", BAD if cell.head == "same" else CLEAN_2)
        _commit(repo, "base")
    _attach_remote(repo, template, cell)
    if cell.head == "ahead":
        _write(repo, "a.py", BAD)
        _commit(repo, "adds a block finding")


def template_key(cell: Cell) -> tuple[str, str]:
    return (cell.remote, cell.head)


def instantiate(template: Path, cell_dir: Path, cell: Cell) -> Path:
    """Copy the template and apply the config and state axes; returns the repo root."""
    shutil.copytree(template, cell_dir, symlinks=True)
    repo = (cell_dir / "repo").resolve()
    for remote in git(repo, "remote").split():
        old = git(repo, "remote", "get-url", remote)
        git(repo, "remote", "set-url", remote, old.replace(str(template.resolve()), str(cell_dir)))
    _apply_state(repo, cell.state)
    _apply_config(repo, cell.config)
    return repo


def _apply_config(repo: Path, config: str) -> None:
    path = repo / "topdown.toml"
    if config == "loosened":
        path.write_text(LOOSENED, encoding="utf-8")
    elif config == "broken":
        path.write_text(BROKEN, encoding="utf-8")
    elif config == "deleted":
        path.unlink()


def _apply_state(repo: Path, state: str) -> None:
    if state == "deleted":
        return
    if state == "corrupt":
        log_dir = repo / ".topdown"
        log_dir.mkdir(exist_ok=True)
        (log_dir / "stop-state.json").write_text("{not json", encoding="utf-8")
        return
    from topdown.shell.setup_health import setup_health

    base = setup_health(repo).base
    write_state(repo, current_state(base))
