"""Git memory of the trust point: a backup ref and the file's history, so a deletion is seen.

`.topdown/trust.toml` lives in a folder that looks like scratch space. `refs/topdown/trust` holds a
copy of the record as a blob, and git history may hold the file itself; either proves a trust point
once existed.
"""

from __future__ import annotations

from pathlib import Path

from topdown.shell.git import _run_git

TRUST_REF = "refs/topdown/trust"
_TRUST_PATH = ".topdown/trust.toml"


# [L1] Back Up The Trust File As A Blob Under `refs/topdown/trust`; The Failure Reason Or None
def save_trust_ref(git_top: Path, trust_file: Path) -> str | None:
    out, rc = _run_git(git_top, ("hash-object", "-w", "--", str(trust_file)))
    sha = out.decode("utf-8", errors="replace").strip() if out is not None and rc == 0 else ""
    if not sha:
        return "could not store the trust backup in git"
    _, rc = _run_git(git_top, ("update-ref", TRUST_REF, sha))
    return None if rc == 0 else "could not update refs/topdown/trust"


# [L1] Whether A Trust Point Ever Existed Here: The Backup Ref, Or Any Commit That Touched The File
def trust_ever_recorded(git_top: Path) -> bool:
    _, rc = _run_git(git_top, ("rev-parse", "--verify", "--quiet", TRUST_REF))
    if rc == 0:
        return True
    out, rc = _run_git(git_top, ("log", "-1", "--format=%H", "HEAD", "--", _TRUST_PATH))
    return rc == 0 and bool(out and out.strip())
