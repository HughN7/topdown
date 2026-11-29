"""Git queries for the shell: changed-file resolution (--changed), recent churn counts,
HEAD blobs and working-copy diff hunks for the hook."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from topdown.shell.rename_match import moved_source

GIT_TIMEOUT_SECONDS = 30
MAX_MOVE_CANDIDATES = 50
HeadStatus = Literal["tracked", "untracked", "no-head", "not-git", "error"]
_HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class HeadBlob:
    status: HeadStatus
    text: str = ""
    rename_from: str = ""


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


# [L0] Text Of A File At A Ref (Default HEAD), Or Why There Is None (not-git, no-head, untracked)
def head_blob(path: Path, ref: str = "HEAD") -> HeadBlob:
    git_root = _git_root(path.parent)
    if git_root is None:
        return HeadBlob("not-git")
    rel_posix = _repo_relative_posix(git_root, path)
    if rel_posix is None:
        return HeadBlob("not-git")
    _, head_rc = _run_git(git_root, ("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"))
    if head_rc != 0:
        return HeadBlob("no-head")
    in_head, listed_ok = _in_head(git_root, rel_posix, ref)
    if not listed_ok:
        return HeadBlob("error")
    head_path = rel_posix if in_head else _renamed_from(git_root, rel_posix, ref)
    if head_path is None and not in_head:
        head_path = _moved_from(git_root, path, rel_posix, ref)
    if head_path is None:
        return HeadBlob("untracked")
    out, rc = _run_git(git_root, ("show", f"{ref}:{head_path}"))
    if out is None or rc != 0:
        return HeadBlob("error")
    return HeadBlob(
        "tracked",
        out.decode("utf-8", errors="replace"),
        rename_from="" if in_head else head_path,
    )


# [L0] Added, Changed Or Deletion-Point Line Ranges Of The Working Copy vs HEAD (Empty On Error)
def diff_hunks(path: Path, rename_from: str = "") -> tuple[tuple[int, int], ...]:
    out, rc = _run_git(path.parent, _diff_args(path, rename_from))
    if out is None or rc != 0:
        return ()
    spans = (_hunk_span(line) for line in out.decode("utf-8", errors="replace").splitlines())
    return tuple(span for span in spans if span is not None)


# [L1] `git diff` Arguments For One File; A Renamed File Is Diffed Against Its HEAD Path
def _diff_args(path: Path, rename_from: str) -> tuple[str, ...]:
    base = ("diff", "--no-color", "--no-ext-diff", "-U0")
    if not rename_from:
        return (*base, "HEAD", "--", path.name)
    git_root = _git_root(path.parent)
    rel_posix = _repo_relative_posix(git_root, path) if git_root is not None else None
    if rel_posix is None:
        return (*base, "HEAD", "--", path.name)
    return (*base, "-M", "HEAD", "--", f":(top){rel_posix}", f":(top){rename_from}")


# [L1] Whether HEAD Lists The Path (Second Value False When Git Itself Failed)
def _in_head(git_root: Path, rel_posix: str, ref: str) -> tuple[bool, bool]:
    out, rc = _run_git(git_root, ("ls-tree", "--name-only", "-z", ref, "--", rel_posix))
    if out is None or rc != 0:
        return False, False
    return bool(out.strip(b"\x00")), True


# [L1] The HEAD Path A Renamed Working-Copy File Came From (None When It Is Not A Rename)
def _renamed_from(git_root: Path, rel_posix: str, ref: str) -> str | None:
    out, rc = _run_git(git_root, ("diff", "-M", "--name-status", "-z", ref))
    if out is None or rc != 0:
        return None
    entries = [entry.decode("utf-8", errors="replace") for entry in out.split(b"\x00")]
    return _rename_source(entries, rel_posix)


# [L1] HEAD Path An Untracked File Was Plain-`mv`d From (None Without A Matching Deleted File)
def _moved_from(git_root: Path, path: Path, rel_posix: str, ref: str) -> str | None:
    deleted, listed_ok = _deleted_paths(git_root, ref)
    if not listed_ok or not deleted:
        return None
    try:
        new_text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    texts: dict[str, str] = {}
    for old_rel in deleted[:MAX_MOVE_CANDIDATES]:
        out, rc = _run_git(git_root, ("show", f"{ref}:{old_rel}"))
        if out is not None and rc == 0:
            texts[old_rel] = out.decode("utf-8", errors="replace")
    return moved_source(rel_posix, new_text, texts)


# [L2] Tracked Paths The Working Copy Deleted Since The Ref (Second Value False On A Git Failure)
def _deleted_paths(git_root: Path, ref: str) -> tuple[tuple[str, ...], bool]:
    out, rc = _run_git(git_root, ("diff", "--name-only", "--diff-filter=D", "-z", ref))
    if out is None or rc != 0:
        return (), False
    names = (entry.decode("utf-8", errors="replace") for entry in out.split(b"\x00"))
    return tuple(name for name in names if name), True


# [L2] Old Path Of The Rename Whose New Path Is rel_posix, From `--name-status -z` Entries
def _rename_source(entries: list[str], rel_posix: str) -> str | None:
    position = 0
    while position < len(entries) and entries[position]:
        width = 3 if entries[position][0] in "RC" else 2
        record = entries[position : position + width]
        if width == 3 and len(record) == 3 and record[0][0] == "R" and record[2] == rel_posix:
            return record[1]
        position += width
    return None


# [L2] Resolved Repository Root Above A Directory (None Outside Git Or Without Git)
def _git_root(probe_dir: Path) -> Path | None:
    out, rc = _run_git(probe_dir, ("rev-parse", "--show-toplevel"))
    if out is None or rc != 0:
        return None
    return Path(out.decode("utf-8", errors="replace").rstrip("\r\n")).resolve()


# [L3] Posix Path Of A File Relative To The Repository Root (None If Outside It)
def _repo_relative_posix(git_root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(git_root).as_posix()
    except ValueError:
        return None


# [L1] New-Side Line Span Of One Hunk Header; A Pure Deletion Anchors At The Line Before It
def _hunk_span(line: str) -> tuple[int, int] | None:
    match = _HUNK_HEADER.match(line)
    if match is None:
        return None
    start = int(match.group(1))
    count = int(match.group(2)) if match.group(2) is not None else 1
    if count == 0:
        anchor = max(start, 1)
        return (anchor, anchor)
    return (start, start + count - 1)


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
