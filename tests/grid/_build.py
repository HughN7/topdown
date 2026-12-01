"""Real temp repos for the grid: one template per (remote, trust, head), copied once per cell."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.grid._axes import Cell
from topdown.shell.stop_report import StopState, current_state, write_state
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, root_trust, write_trust
from topdown.shell.trust_ref import TRUST_REFS, trust_ref_for

CONFIG = "require_tier_tags = false\n"
LOOSENED = CONFIG + '[rules]\n"CANON-05" = "off"\n'
BROKEN = "[[[ not toml\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
CLEAN_2 = "def f(a: int) -> int:\n    return a + 1\n"
BAD = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
MANIFEST = "grid-manifest.json"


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


def _record_gone_trust(repo: Path) -> None:
    """Trust a commit, then drop that commit and every trace of it from the object store."""
    _commit(repo, "to be lost")
    write_trust(repo)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    git(repo, "reflog", "expire", "--expire=now", "--all")
    git(repo, "gc", "-q", "--prune=now")


def _damage_trust(repo: Path, trust: str) -> None:
    trust_file = repo / TRUST_DIR / TRUST_NAME
    if trust == "hand_edited":
        text = trust_file.read_text(encoding="utf-8")
        trust_file.write_text(text.replace('config_hash = "', 'config_hash = "0', 1), "utf-8")
    elif trust == "deleted":
        trust_file.unlink()


def build_template(template: Path, cell: Cell) -> None:
    """The repo for one (remote, trust, head): history, remote, trust file, nothing else."""
    template.mkdir(parents=True)
    repo = template / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    _write(repo, "topdown.toml", CONFIG)
    if cell.trust == "empty_init":
        write_trust(repo)  # recorded on an unborn init: the trust commit is empty
    if cell.head == "unborn":
        _write(repo, "a.py", BAD)
    else:
        _write(repo, "a.py", CLEAN)
        _commit(repo, "old")
        if cell.trust == "valid_older":
            write_trust(repo)
        _write(repo, "a.py", BAD if cell.head == "same" else CLEAN_2)
        _commit(repo, "base")
    _attach_remote(repo, template, cell)
    if cell.head == "ahead":
        _write(repo, "a.py", BAD)
        _commit(repo, "adds a block finding")
    if cell.trust == "gone":
        _record_gone_trust(repo)
    if cell.trust in ("valid_head", "hand_edited", "deleted"):
        write_trust(repo)
        _damage_trust(repo, cell.trust)
    trust_existed = (repo / TRUST_DIR / TRUST_NAME).exists() or cell.trust == "deleted"
    (template / MANIFEST).write_text(json.dumps({"trust_file": trust_existed}), "utf-8")


def template_key(cell: Cell) -> tuple[str, str, str]:
    return (cell.remote, cell.trust, cell.head)


def _move_backup_ref(repo: Path) -> None:
    """The trust backup ref is named after the git dir, so a copied repo needs it renamed."""
    listing = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", TRUST_REFS)
    for line in listing.splitlines():
        old, sha = line.split()
        git(repo, "update-ref", "-d", old)
        git(repo, "update-ref", trust_ref_for(repo), sha)


def instantiate(template: Path, cell_dir: Path, cell: Cell) -> Path:
    """Copy the template and apply the config and state axes; returns the repo root."""
    shutil.copytree(template, cell_dir, symlinks=True)
    repo = (cell_dir / "repo").resolve()
    for remote in git(repo, "remote").split():
        old = git(repo, "remote", "get-url", remote)
        git(repo, "remote", "set-url", remote, old.replace(str(template.resolve()), str(cell_dir)))
    _move_backup_ref(repo)
    _apply_state(repo, cell.state, json.loads((cell_dir / MANIFEST).read_text("utf-8")))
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


def _apply_state(repo: Path, state: str, manifest: dict[str, bool]) -> None:
    if state == "deleted":
        return
    if state == "corrupt":
        log_dir = repo / ".topdown"
        log_dir.mkdir(exist_ok=True)
        (log_dir / "stop-state.json").write_text("{not json", encoding="utf-8")
        return
    # "present": the state a real earlier Stop would have recorded for this setup, before the
    # config edit (so a later move is visible), then the trust file as it was at that Stop.
    from topdown.shell.setup_health import setup_health

    base = setup_health(repo).base
    previous = current_state(base, root_trust(repo), manifest["trust_file"])
    write_state(repo, StopState(previous.base, previous.trust, manifest["trust_file"]))
