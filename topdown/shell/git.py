"""Git queries for the shell: changed-file resolution (--changed) and recent churn counts."""

from __future__ import annotations

import subprocess
from pathlib import Path

GIT_TIMEOUT_SECONDS = 30


# [L0] Resolve Files Changed Relative To A Base Ref (None On Error, With A Message)
def resolve_changed_paths(
    repo_probe: Path, base_ref: str
) -> tuple[frozenset[Path] | None, str | None]:
    if base_ref.startswith("-"):
        return None, f"Invalid git ref for --changed: '{base_ref}'."
    probe_dir = repo_probe if repo_probe.is_dir() else repo_probe.parent
    top_out, top_rc = _run_git(probe_dir, ("rev-parse", "--show-toplevel"))
    if top_out is None or top_rc != 0:
        return None, "--changed requires a git repository (git rev-parse failed)."
    git_root = Path(top_out.decode("utf-8", errors="replace").rstrip("\r\n")).resolve()
    rel_paths, error = _changed_relative_paths(git_root, base_ref)
    if rel_paths is None:
        return None, error
    return frozenset((git_root / rel).resolve() for rel in rel_paths), None


# [L0] Commits-Per-File Counts Over The Last N Days (Empty Outside Git Or On Error)
def collect_git_churn(root_dir: Path, days: int = 90) -> dict[str, int]:
    out, rc = _run_git(
        root_dir,
        ("log", f"--since={days}.days", "--name-only", "--pretty=format:", "--relative", "-z"),
    )
    if out is None or rc != 0:
        return {}
    counts: dict[str, int] = {}
    for entry in out.split(b"\x00"):
        name = entry.decode("utf-8", errors="replace").strip("\n")
        if name:
            counts[name] = counts.get(name, 0) + 1
    return counts


# [L1] Relative Paths Changed Against The Ref (None With A Message On Failure)
def _changed_relative_paths(git_root: Path, base_ref: str) -> tuple[set[str] | None, str | None]:
    queries = [
        ("diff", "--name-only", "-z", "HEAD"),
        ("ls-files", "--others", "--exclude-standard", "-z"),
    ]
    if base_ref == "HEAD":
        _, head_rc = _run_git(git_root, ("rev-parse", "--verify", "--quiet", "HEAD"))
        if head_rc != 0:
            return _unborn_head_paths(git_root)
    else:
        _, ref_rc = _run_git(
            git_root, ("rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}")
        )
        if ref_rc != 0:
            return None, f"Invalid git ref for --changed: '{base_ref}'."
        queries.insert(0, ("diff", "--name-only", "-z", f"{base_ref}...HEAD"))
    rel_paths: set[str] = set()
    for git_args in queries:
        out, rc = _run_git(git_root, git_args)
        if out is None or rc != 0:
            return None, f"Failed to query git changed files for '{base_ref}'."
        rel_paths.update(
            entry.decode("utf-8", errors="replace") for entry in out.split(b"\x00") if entry
        )
    return rel_paths, None


# [L2] Changed Paths In A Repository With No Commits Yet
def _unborn_head_paths(git_root: Path) -> tuple[set[str] | None, str | None]:
    out, rc = _run_git(git_root, ("status", "--porcelain=v1", "-z", "--untracked-files=all"))
    if out is None or rc != 0:
        return None, "Failed to inspect git working tree status."
    return set(_parse_porcelain_z_paths(out)), None


# [L3] Paths Out Of `git status --porcelain=v1 -z` (Renames Consume Two Entries)
def _parse_porcelain_z_paths(raw_output: bytes) -> tuple[str, ...]:
    entries = raw_output.split(b"\x00")
    paths: list[str] = []
    idx = 0
    while idx < len(entries):
        entry = entries[idx]
        step = 1
        if len(entry) >= 4:
            paths.append(entry[3:].decode("utf-8", errors="replace"))
            step = 2 if chr(entry[0]) in "RC" or chr(entry[1]) in "RC" else 1
        idx += step
    return tuple(paths)


# [L3] Run Git, Returning (stdout bytes or None on launch failure, return code)
def _run_git(cwd_dir: Path, git_args: tuple[str, ...]) -> tuple[bytes | None, int]:
    try:
        proc = subprocess.run(
            ["git", *git_args],
            cwd=str(cwd_dir),
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, 1
    return proc.stdout, proc.returncode
