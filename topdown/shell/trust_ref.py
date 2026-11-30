"""Git memory of the trust point: a per-worktree backup ref, and the files' history.

`.topdown/trust.toml` lives in a folder that looks like scratch space. A copy of the record is kept
as a blob under `refs/topdown/trust/<id of this worktree's git dir>`; git history may also hold
the files. Other worktrees' refs and HEAD's committed file are further copies of the same record.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from topdown.shell.git import _run_git

TRUST_REFS = "refs/topdown/trust"
_TRUST_PATH = ".topdown/trust.toml"
_CONFIG_PATH = ":(glob)**/topdown.toml"


# [L0] Back Up The Trust File As A Blob Under This Worktree's Ref; The Failure Reason Or None
def save_trust_ref(git_top: Path, trust_file: Path) -> str | None:
    out, rc = _run_git(git_top, ("hash-object", "-w", "--", str(trust_file)))
    sha = out.decode("utf-8", errors="replace").strip() if out is not None and rc == 0 else ""
    if not sha:
        return "could not store the trust backup in git"
    _, rc = _run_git(git_top, ("update-ref", trust_ref_for(git_top), sha))
    return None if rc == 0 else "could not update the trust backup ref"


# [L0] The Backed-Up Trust Text For This Worktree; Else None
def read_backup(git_top: Path) -> str | None:
    return _blob_text(git_top, trust_ref_for(git_top))


# [L0] Other Copies Of The Trust Record: Every Worktree's Backup Ref, And HEAD's Committed File
def other_copies(git_top: Path) -> list[str]:
    out, rc = _run_git(git_top, ("for-each-ref", "--format=%(objectname)", TRUST_REFS))
    shas = out.decode("utf-8", errors="replace").split() if out is not None and rc == 0 else []
    texts = [_blob_text(git_top, sha) for sha in (*shas, f"HEAD:{_TRUST_PATH}")]
    return [text for text in texts if text is not None]


# [L0] Whether This Is A Shallow Clone (Older Commits, Such As A Trust Commit, May Be Missing)
def is_shallow(git_top: Path) -> bool:
    out, rc = _run_git(git_top, ("rev-parse", "--is-shallow-repository"))
    return rc == 0 and out is not None and out.strip() == b"true"


# [L0] Whether Topdown Was Set Up Here Before: A Backup, Or A Commit That Touched Either File
def setup_existed(git_top: Path, backup: str | None) -> bool:
    return trust_existed(git_top, backup) or _in_history(git_top, _CONFIG_PATH)


# [L1] Whether A Trust Point Ever Existed Here: A Backup, Or A Commit That Touched The File
def trust_existed(git_top: Path, backup: str | None) -> bool:
    return backup is not None or _in_history(git_top, _TRUST_PATH)


# [L1] Whether A Trust Point Exists Or Ever Existed: The File, Any Worktree's Backup Ref, Or History
def trust_point_known(git_top: Path) -> bool:
    out, rc = _run_git(git_top, ("for-each-ref", "--format=%(refname)", TRUST_REFS))
    has_ref = rc == 0 and bool(out and out.strip())
    return has_ref or (git_top / _TRUST_PATH).is_file() or _in_history(git_top, _TRUST_PATH)


# [L1] The Backup Ref Name For This Worktree: First 12 Hex Of Sha1 Over Its Absolute Git Dir
def trust_ref_for(git_top: Path) -> str:
    out, rc = _run_git(git_top, ("rev-parse", "--path-format=absolute", "--absolute-git-dir"))
    line = out.decode("utf-8", errors="replace").strip() if out is not None and rc == 0 else ""
    git_dir = Path(line).resolve().as_posix() if line else ""
    digest = hashlib.sha1(git_dir.encode("utf-8")).hexdigest()  # noqa: S324
    return f"{TRUST_REFS}/{digest[:12]}"


# [L2] A Blob's Text By Name (A Ref, Sha Or Rev:path), Or None When It Does Not Exist
def _blob_text(git_top: Path, name: str) -> str | None:
    out, rc = _run_git(git_top, ("cat-file", "blob", name))
    return out.decode("utf-8", errors="replace") if out is not None and rc == 0 else None


# [L2] Whether Any Commit Reachable From HEAD Touched The Given Path
def _in_history(git_top: Path, rel_path: str) -> bool:
    out, rc = _run_git(git_top, ("log", "-1", "--format=%H", "HEAD", "--", rel_path))
    return rc == 0 and bool(out and out.strip())
