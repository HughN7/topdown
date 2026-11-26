"""Incremental git-changed file resolution and target filtering for Topdown CLI."""

from __future__ import annotations

import subprocess
from pathlib import Path

from engine.coverage import ScanTargets
from engine.specs import SVELTE_PARTIAL_SCOPE, is_svelte_path


# [L0]
def resolve_changed_paths(repo_probe: Path, base_ref: str) -> tuple[frozenset[Path] | None, str | None]:
    if base_ref.startswith("-"):
        return None, f"Invalid git ref for --changed: '{base_ref}'."
    probe_dir = repo_probe if repo_probe.is_dir() else repo_probe.parent
    top_out, top_rc, top_err = _run_git_bytes(probe_dir, ("rev-parse", "--show-toplevel"))
    if top_err is not None or top_rc != 0 or top_out is None:
        return None, "--changed requires a git repository (git rev-parse failed)."
    git_root = Path(top_out.decode("utf-8", errors="replace").rstrip("\r\n")).resolve()
    queries: list[tuple[str, ...]] = [
        ("diff", "--name-only", "-z", "HEAD"),
        ("ls-files", "--others", "--exclude-standard", "-z"),
    ]
    if base_ref == "HEAD":
        _, head_rc, head_err = _run_git_bytes(git_root, ("rev-parse", "--verify", "--quiet", "HEAD"))
        if head_err is not None:
            return None, head_err
        is_unborn = head_rc != 0
    else:
        _, ref_rc, ref_err = _run_git_bytes(git_root, ("rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}"))
        if ref_err is not None or ref_rc != 0:
            return None, f"Invalid git ref for --changed: '{base_ref}'."
        queries.insert(0, ("diff", "--name-only", "-z", f"{base_ref}...HEAD"))
        is_unborn = False
    if is_unborn:
        status_out, status_rc, status_err = _run_git_bytes(
            git_root, ("status", "--porcelain=v1", "-z", "--untracked-files=all")
        )
        if status_err is not None or status_rc != 0 or status_out is None:
            return None, status_err or "Failed to inspect git working tree status."
        return frozenset((git_root / rel_entry).resolve() for rel_entry in parse_porcelain_z_paths(status_out)), None
    rel_paths_set: set[str] = set()
    for git_args in queries:
        cmd_out, cmd_rc, cmd_err = _run_git_bytes(git_root, git_args)
        if cmd_err is not None or cmd_rc != 0 or cmd_out is None:
            return None, cmd_err or f"Failed to query git changed files for '{base_ref}'."
        rel_paths_set.update(
            entry.decode("utf-8", errors="replace") for entry in cmd_out.split(b"\x00") if entry
        )
    return frozenset((git_root / rel_entry).resolve() for rel_entry in rel_paths_set), None


# [L0]
def _run_git_bytes(cwd_dir: Path, git_args: tuple[str, ...]) -> tuple[bytes | None, int, str | None]:
    try:
        proc = subprocess.run(
            ["git", *git_args],
            cwd=str(cwd_dir),
            capture_output=True,
        )
    except OSError as exc:
        return None, 1, f"--changed failed to invoke git ({exc})."
    return proc.stdout, proc.returncode, None


# [L3]
def parse_porcelain_z_paths(raw_output: bytes) -> tuple[str, ...]:
    entries = raw_output.split(b"\x00")
    paths: list[str] = []
    idx = 0
    while idx < len(entries):
        entry = entries[idx]
        if len(entry) < 4:
            idx += 1
            continue
        status_x = chr(entry[0])
        status_y = chr(entry[1])
        first_path = entry[3:].decode("utf-8", errors="replace")
        if first_path:
            paths.append(first_path)
        idx += 2 if (status_x in {"R", "C"} or status_y in {"R", "C"}) else 1
    return tuple(paths)


# [L3]
def filter_targets_to_changed(targets: ScanTargets, changed_paths: frozenset[Path]) -> ScanTargets:
    normalized_changed = frozenset(entry.resolve() for entry in changed_paths)
    filtered_files = tuple(
        file_path
        for file_path in targets.files
        if file_path in changed_paths or file_path.resolve() in normalized_changed
    )
    partial_files = sum(1 for file_path in filtered_files if is_svelte_path(file_path))
    partial_scopes = (SVELTE_PARTIAL_SCOPE,) if partial_files > 0 else ()
    return ScanTargets(
        files=filtered_files,
        partial_files=partial_files,
        partial_scopes=partial_scopes,
        excluded_count=targets.excluded_count,
        unsupported_files=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
    )
