"""Git memory of the trust point: a per-worktree backup ref, and the files' history.

`.topdown/trust.toml` lives in a folder that looks like scratch space. A copy of the record is kept
as a blob under `refs/topdown/trust/<id of this worktree's git dir>`; git history may also hold
the files. The older shared `refs/topdown/trust` is still read, for the main worktree only.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from topdown.shell.git import _run_git

OLD_TRUST_REF = "refs/topdown/trust"
_TRUST_PATH = ".topdown/trust.toml"
_CONFIG_PATH = ":(glob)**/topdown.toml"


# [L0] Back Up The Trust File As A Blob Under This Worktree's Ref; The Failure Reason Or None
def save_trust_ref(git_top: Path, trust_file: Path) -> str | None:
    out, rc = _run_git(git_top, ("hash-object", "-w", "--", str(trust_file)))
    sha = out.decode("utf-8", errors="replace").strip() if out is not None and rc == 0 else ""
    if not sha:
        return "could not store the trust backup in git"
    ref, is_main = _ref_and_main(git_top)
    if is_main:  # the legacy ref would block a ref under its own name
        _run_git(git_top, ("update-ref", "-d", OLD_TRUST_REF))
    _, rc = _run_git(git_top, ("update-ref", ref, sha))
    return None if rc == 0 else "could not update the trust backup ref"


# [L0] The Backed-Up Trust Text For This Worktree (Legacy Shared Ref For The Main One); Else None
def read_backup(git_top: Path) -> str | None:
    ref, is_main = _ref_and_main(git_top)
    refs = [ref, OLD_TRUST_REF] if is_main else [ref]
    for ref in refs:
        out, rc = _run_git(git_top, ("cat-file", "blob", ref))
        if out is not None and rc == 0:
            return out.decode("utf-8", errors="replace")
    return None


# [L0] Whether Topdown Was Set Up Here Before: A Backup, Or A Commit That Touched Either File
def setup_existed(git_top: Path, backup: str | None) -> bool:
    return trust_existed(git_top, backup) or _in_history(git_top, _CONFIG_PATH)


# [L1] Whether A Trust Point Ever Existed Here: A Backup, Or A Commit That Touched The File
def trust_existed(git_top: Path, backup: str | None) -> bool:
    return backup is not None or _in_history(git_top, _TRUST_PATH)


# [L1] The Backup Ref Name For This Worktree: First 12 Hex Of Sha1 Over Its Absolute Git Dir
def trust_ref_for(git_top: Path) -> str:
    return _ref_and_main(git_top)[0]


# [L2] This Worktree's Backup Ref Name, And Whether It Is The Main Worktree, From One Git Call
def _ref_and_main(git_top: Path) -> tuple[str, bool]:
    out, rc = _run_git(
        git_top, ("rev-parse", "--path-format=absolute", "--absolute-git-dir", "--git-common-dir")
    )
    lines = (
        out.decode("utf-8", errors="replace").splitlines() if out is not None and rc == 0 else []
    )
    git_dir = Path(lines[0]).resolve().as_posix() if lines else ""
    common = Path(lines[1]).resolve().as_posix() if len(lines) > 1 else ""
    digest = hashlib.sha1(git_dir.encode("utf-8")).hexdigest()  # noqa: S324
    return f"{OLD_TRUST_REF}/{digest[:12]}", bool(git_dir) and git_dir == common


# [L2] Whether Any Commit Reachable From HEAD Touched The Given Path
def _in_history(git_top: Path, rel_path: str) -> bool:
    out, rc = _run_git(git_top, ("log", "-1", "--format=%H", "HEAD", "--", rel_path))
    return rc == 0 and bool(out and out.strip())
