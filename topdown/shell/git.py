"""Git queries for the shell: changed-file resolution (--changed), recent churn counts,
HEAD blobs and working-copy diff hunks for the hook."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from topdown.shell.git_blobs import cached_blob
from topdown.shell.git_deadline import git_call_seconds, git_stalled, note_git_stall
from topdown.shell.git_refs import is_full_commit_id, is_option_like
from topdown.shell.rename_match import moved_source

_ROOT_MEMO: ContextVar[dict[Path, Path | None] | None] = ContextVar("git_root_memo", default=None)
_RUN_MEMO: ContextVar[dict[tuple[Path, tuple[str, ...]], tuple[bytes | None, int]] | None] = (
    ContextVar("git_run_memo", default=None)
)
_MEMO_VERBS = frozenset({"rev-parse", "ls-tree", "symbolic-ref", "merge-base", "diff", "show"})
MAX_MOVE_CANDIDATES = 50
HeadStatus = Literal["tracked", "untracked", "no-head", "not-git", "error"]
BaseSource = Literal["remote", "trust", "head", "none"]
HEAD_FALLBACK_NOTICE = (
    "Topdown: no remote default branch and no trust point; comparing against HEAD, "
    "so committed work counts as reviewed."
)
MERGE_BASE_NOTICE = (
    "Topdown: no common ancestor with {remote} (shallow clone or unrelated history); "
    "comparing against HEAD."
)
TRUST_MISSING_NOTICE = (
    "Topdown: trust point commit {commit} is not in this history; comparing against HEAD."
)
_HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class HeadBlob:
    status: HeadStatus
    text: str = ""
    rename_from: str = ""


@dataclass(frozen=True)
class BaseRef:
    ref: str | None
    source: BaseSource
    label: str = ""
    notice: str = ""


# [L0] Resolve Files Changed Relative To A Base Ref (None On Error, With A Message)
def resolve_changed_paths(
    repo_probe: Path, base_ref: str
) -> tuple[frozenset[Path] | None, str | None]:
    if is_option_like(base_ref):
        return None, f"Invalid git ref for --changed: '{base_ref}'."
    git_root = _git_root(probe_dir_of(repo_probe))
    if git_root is None:
        return None, "--changed requires a git repository (git rev-parse failed)."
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


# [L0] Text Of A File At A Ref (Default HEAD; None Means No Base), Or Why There Is None
def head_blob(path: Path, ref: str | None = "HEAD") -> HeadBlob:
    git_root = _git_root(path.parent)
    if git_root is None:
        return HeadBlob("error" if git_stalled() else "not-git")  # Why: a silent git is no non-repo
    rel_posix = _repo_relative_posix(git_root, path)
    if rel_posix is None:
        return HeadBlob("not-git")
    if ref is None:
        return HeadBlob("no-head")
    prefetched = cached_blob(git_root, ref, rel_posix)
    if prefetched is not None:  # read in one batch by the Stop check; present at the ref
        return HeadBlob("tracked", prefetched)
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


# [L0] The Base To Compare Against: Remote Default Merge-Base, Else Trust Point, Else HEAD
def resolve_base_ref(probe: Path, trust_commit: str | None = None) -> BaseRef:
    git_root = _git_root(probe_dir_of(probe))
    if git_root is None:
        return BaseRef("HEAD", "none")
    remote_ref = _remote_default_ref(git_root)
    remote = _remote_base(git_root, remote_ref) if remote_ref is not None else None
    if remote is not None:
        return remote
    if trust_commit is not None:
        return _trust_base(git_root, trust_commit)
    if remote_ref is not None:
        return BaseRef("HEAD", "head", "HEAD", MERGE_BASE_NOTICE.format(remote=remote_ref))
    return BaseRef("HEAD", "head", "HEAD", HEAD_FALLBACK_NOTICE)


# [L0] Paths Changed Since The Base (Every Tracked Or Untracked File When The Base Ref Is None)
def changed_since_base(
    probe: Path, base: BaseRef, *, resolved: bool = True
) -> tuple[frozenset[Path] | None, str | None]:
    git_root = _git_root(probe_dir_of(probe))
    if git_root is None:
        return None, "--changed requires a git repository (git rev-parse failed)."
    if base.ref is None:
        rel_paths, error = _every_relative_path(git_root)
    elif is_option_like(base.ref):
        return None, f"Invalid git ref for --changed: '{base.ref}'."
    else:
        rel_paths, error = _changed_relative_paths(git_root, base.ref)
    if rel_paths is None:
        return None, error
    return frozenset(
        (git_root / rel).resolve() if resolved else git_root / rel for rel in rel_paths
    ), None


# [L1] Every Tracked-Or-Untracked Relative Path In The Working Tree (None With A Message On Failure)
def _every_relative_path(git_root: Path) -> tuple[set[str] | None, str | None]:
    out, rc = _run_git(git_root, ("ls-files", "-co", "--exclude-standard", "-z"))
    if out is None or rc != 0:
        return None, "Failed to list git files."
    return set(_z_entries(out)), None


# [L0] Which Of The Given Repo-Relative Paths Exist At A Ref (None On A Git Failure)
def present_paths(git_root: Path, ref: str, rel_paths: Sequence[str]) -> frozenset[str] | None:
    if is_option_like(ref):
        return None
    if not rel_paths:
        return frozenset()
    out, rc = _run_git(git_root, ("ls-tree", "--name-only", "-z", ref, "--", *rel_paths))
    if out is None or rc != 0:
        return None
    return frozenset(_z_entries(out))


# [L0] Text Of A Repo-Relative File At A Ref (None When Git Cannot Show It)
def blob_text(git_root: Path, ref: str, rel_posix: str) -> str | None:
    if is_option_like(ref):
        return None
    out, rc = _run_git(git_root, ("show", f"{ref}:{rel_posix}"))
    if out is None or rc != 0:
        return None
    return out.decode("utf-8", errors="replace")


# [L0] The Remote Base: (Merge-Base BaseRef Or None, Remote Default Ref Or None When No Remote)
def remote_base_of(git_root: Path) -> tuple[BaseRef | None, str | None]:
    remote_ref = _remote_default_ref(git_root)
    if remote_ref is None:
        return None, None
    return _remote_base(git_root, remote_ref), remote_ref


# [L1] The Configured Remote Names, In Git's Order (Empty Outside Git Or On A Git Error)
def remote_names(git_root: Path) -> tuple[str, ...]:
    out, rc = _run_git(git_root, ("remote",))
    if out is None or rc != 0:
        return ()
    return tuple(out.decode("utf-8", errors="replace").split())


# [L0] Merge-Base With A Trust Commit As A Base (Empty Commit: No Base); None When Unreachable
def trust_base_of(git_root: Path, trust_commit: str) -> BaseRef | None:
    base = _trust_base(git_root, trust_commit)
    return base if base.source == "trust" else None


# [L1] Remote Default Branch As `<remote>/<name>`: HEAD Symref, Then `main`, Then `master`
def _remote_default_ref(git_root: Path) -> str | None:
    for candidate in _candidate_refs(git_root):
        if resolve_commit(git_root, f"refs/remotes/{candidate}") is not None:
            return candidate
    return None


# [L2] Default-Branch Names To Try, In Order: `origin`, Else The Only Remote; Each Remote Offers
# Its HEAD Symref, Then `main`, Then `master` (Never Another Remote Chosen By An Upstream Setting)
def _candidate_refs(git_root: Path) -> tuple[str, ...]:
    out, rc = _run_git(git_root, ("remote",))
    listed = out.decode("utf-8", errors="replace").split() if out is not None and rc == 0 else []
    refs: list[str] = []
    for remote in dict.fromkeys(["origin", *(listed if len(listed) == 1 else [])]):
        out, rc = _run_git(git_root, ("symbolic-ref", "-q", f"refs/remotes/{remote}/HEAD"))
        symref = out.decode("utf-8", errors="replace").strip() if out and rc == 0 else ""
        refs.extend((symref.removeprefix("refs/remotes/"), f"{remote}/main", f"{remote}/master"))
    return tuple(ref for ref in refs if ref)


# [L1] Merge-Base With The Remote Default Branch (None When The Remote Shares No History With HEAD)
def _remote_base(git_root: Path, remote_ref: str) -> BaseRef | None:
    sha = _merge_base(git_root, "HEAD", remote_ref)
    if sha is None:
        return None
    return BaseRef(sha, "remote", remote_ref)


# [L1] Merge-Base With A Trust Point (Empty: No Base; Not A Full Commit Id Or Missing: HEAD)
def _trust_base(git_root: Path, trust_commit: str) -> BaseRef:
    if not trust_commit:
        return BaseRef(None, "trust", "trust point")
    commit = resolve_commit(git_root, trust_commit) if is_full_commit_id(trust_commit) else None
    sha = _merge_base(git_root, "HEAD", commit) if commit is not None else None
    if sha is None:
        notice = TRUST_MISSING_NOTICE.format(commit=trust_commit[:12])
        return BaseRef("HEAD", "head", "HEAD", notice)
    return BaseRef(sha, "trust", "trust point")


# [L2] Full Sha Of A Revision That Names An Existing Commit (None When Missing Or Not A Commit)
def resolve_commit(git_root: Path, rev: str) -> str | None:
    if is_option_like(rev):
        return None
    out, rc = _run_git(git_root, ("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"))
    if out is None or rc != 0:
        return None
    return out.decode("utf-8", errors="replace").strip() or None


# [L2] Best Common Ancestor Of Two Revisions (None When There Is None Or Git Fails)
def _merge_base(git_root: Path, left: str, right: str) -> str | None:
    out, rc = _run_git(git_root, ("merge-base", left, right))
    if out is None or rc != 0:
        return None
    return out.decode("utf-8", errors="replace").strip() or None


# [L0] Added, Changed Or Deletion-Point Line Ranges Of The Working Copy vs A Ref (Empty On Error)
def diff_hunks(path: Path, rename_from: str = "", ref: str = "HEAD") -> tuple[tuple[int, int], ...]:
    out, rc = _run_git(path.parent, _diff_args(path, rename_from, ref))
    if out is None or rc != 0:
        return ()
    spans = (_hunk_span(line) for line in out.decode("utf-8", errors="replace").splitlines())
    return tuple(span for span in spans if span is not None)


# [L1] `git diff` Arguments For One File vs A Ref; A Renamed File Is Diffed Against Its Ref Path
def _diff_args(path: Path, rename_from: str, ref: str) -> tuple[str, ...]:
    base = ("diff", "--no-color", "--no-ext-diff", "-U0")
    if not rename_from:
        return (*base, ref, "--", path.name)
    git_root = _git_root(path.parent)
    rel_posix = _repo_relative_posix(git_root, path) if git_root is not None else None
    if rel_posix is None:
        return (*base, ref, "--", path.name)
    return (*base, "-M", ref, "--", f":(top){rel_posix}", f":(top){rename_from}")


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


# [L3] Within The Block, Repository-Root Lookups Are Asked Of Git Once Per Directory
@contextmanager
def memoized_git_roots() -> Iterator[None]:
    token = _ROOT_MEMO.set({})
    run_token = _RUN_MEMO.set({})
    try:
        yield
    finally:
        _RUN_MEMO.reset(run_token)
        _ROOT_MEMO.reset(token)


# [L2] Resolved Repository Root Above A Directory (None Outside Git Or Without Git)
def _git_root(probe_dir: Path) -> Path | None:
    memo = _ROOT_MEMO.get()
    if memo is not None and probe_dir in memo:
        return memo[probe_dir]
    out, rc = _run_git(probe_dir, ("rev-parse", "--show-toplevel"))
    root = None
    if out is not None and rc == 0:
        root = Path(out.decode("utf-8", errors="replace").rstrip("\r\n")).resolve()
    if memo is not None:
        memo[probe_dir] = root
    return root


git_root_of = _git_root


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
        rel_paths.update(_z_entries(out))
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


# [L1] Whether Git Ignores A Root-Relative Path (`check-ignore -q`); A Git Failure Is "Not Ignored"
def is_git_ignored(root: Path, rel: str) -> bool:
    out, code = _run_git(root, ("check-ignore", "-q", "--", rel))
    return out is not None and code == 0


# [L3] Run Git, Returning (stdout bytes or None on launch failure, return code)
def _run_git(cwd_dir: Path, git_args: tuple[str, ...]) -> tuple[bytes | None, int]:
    memo = _RUN_MEMO.get()
    key = (cwd_dir.resolve(), git_args)  # Why: one directory, one answer, any symlink spelling
    if memo is not None and key in memo:
        return memo[key]  # read-only verbs only: asked of git once per run
    allowed = git_call_seconds()
    if allowed <= 0:
        note_git_stall(allowed)
        return (None, 1)  # Why: the hook's wall clock is spent; asking git now would get us killed
    try:
        proc = subprocess.run(
            ["git", *git_args],
            cwd=str(cwd_dir),
            capture_output=True,
            timeout=allowed,
            check=False,
        )
        outcome: tuple[bytes | None, int] = (proc.stdout, proc.returncode)
    except subprocess.TimeoutExpired:
        note_git_stall(allowed)
        return (None, 1)  # Why: never memoized, a later ask may do better
    except (OSError, subprocess.SubprocessError):
        outcome = (None, 1)
    if memo is not None and git_args[0] in _MEMO_VERBS:
        memo[key] = outcome
    return outcome


# [L3] Directory To Ask Git From: The Probe If A Directory, Else Its Nearest Existing Ancestor
def probe_dir_of(probe: Path) -> Path:
    current = probe
    while not current.is_dir() and current.parent != current:
        current = current.parent
    return current


# [L3] Non-Empty Names From A NUL-Separated Git Output
def _z_entries(out: bytes) -> tuple[str, ...]:
    return tuple(entry.decode("utf-8", errors="replace") for entry in out.split(b"\x00") if entry)


run_git = _run_git
