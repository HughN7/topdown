"""Trust point file `.topdown/trust.toml` (shell: git and filesystem I/O around the core record).

The file names the commit a human approved and holds a copy of every topdown.toml as it was then.
`topdown trust` writes it; hooks read it through `read_trust`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path, PurePosixPath

from topdown.core.trust_point import TrustRecord, config_tree_hash, parse_trust, render_trust
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.event_log import GITIGNORE_BODY, GITIGNORE_FILE
from topdown.shell.git import _run_git, git_root_of, probe_dir_of
from topdown.shell.git_refs import is_full_commit_id
from topdown.shell.runner import CONFIG_FILENAME, find_config_path

TRUST_DIR = ".topdown"
TRUST_NAME = "trust.toml"
TRUST_IGNORE_RULES = "!.gitignore\n!trust.toml\n"
EXIT_ERROR = 2


# [L0] `topdown trust [PATH]`: Record The Trust Point At The Git Root
def run_trust(path: Path) -> int:
    start = path if path.is_dir() else path.parent
    if git_root_of(start) is None:
        print("Topdown trust: not inside a git repository.", file=sys.stderr)
        return EXIT_ERROR
    if find_config_path(start) is None:
        print(f"Topdown trust: no {CONFIG_FILENAME} found at or above {path}.", file=sys.stderr)
        return EXIT_ERROR
    record, reason = write_trust(start)
    if record is None:
        print(f"Topdown trust: {reason}.", file=sys.stderr)
        return EXIT_ERROR
    commit = record.commit[:12] or "(no commits yet)"
    print(f"Topdown trust point: commit {commit}, config {record.config_hash[:12]}.")
    return 0


# [L1] Record HEAD (Or "" When Unborn) And A Copy Of Every topdown.toml, At The Git Root Of ROOT
def write_trust(root: Path) -> tuple[TrustRecord | None, str | None]:
    git_top = git_root_of(root)
    if git_top is None:
        return None, "not inside a git repository"
    commit = _head_commit(git_top)
    if commit is None:
        return None, "could not read HEAD"
    configs = config_tree_files(git_top)
    record = TrustRecord(commit, config_tree_hash(configs), configs)
    reason = _write_trust_file(git_top, render_trust(record))
    return (None, reason) if reason is not None else (record, None)


# [L1] The Git Root's Trust Record, Valid Only When Its Copies Match Its Hash; Else None
def root_trust(probe: Path) -> TrustRecord | None:
    git_top = git_root_of(probe_dir_of(probe))
    text = None if git_top is None else _read_text(git_top / TRUST_DIR / TRUST_NAME)
    record = None if text is None else parse_trust(text)
    if record is None or config_tree_hash(record.configs) != record.config_hash:
        return None
    return record


# [L2] Every topdown.toml Under ROOT As (Root-Relative Posix Path, LF Text), Sorted By Path
def config_tree_files(root: Path) -> tuple[tuple[str, str], ...]:
    entries: list[tuple[str, str]] = []
    for rel in _config_paths(root):
        text = _read_text(root / rel)
        if text is not None:
            # Copies are stored with LF so the trust file is the same on every platform (the hash
            # already reads CRLF as LF, so the approval does not change).
            entries.append((rel, text.replace("\r\n", "\n")))
    return tuple(sorted(entries, key=lambda entry: entry[0]))


# [L2] Full Id Of HEAD; "" When The Repository Has No Commit Yet; None When Git Gives Something Else
def _head_commit(root: Path) -> str | None:
    out, rc = _run_git(root, ("rev-parse", "--verify", "--quiet", "HEAD^{commit}"))
    if out is None:
        return None
    if rc != 0:
        return ""
    sha = out.decode("utf-8", errors="replace").strip()
    return sha if is_full_commit_id(sha) else None


# [L2] Write `.topdown/trust.toml` (LF) And Its `.gitignore`; The Failure Reason Or None
def _write_trust_file(root: Path, text: str) -> str | None:
    trust_dir = root / TRUST_DIR
    try:
        trust_dir.mkdir(parents=True, exist_ok=True)
        _keep_trust_file_tracked(trust_dir / GITIGNORE_FILE)
        (trust_dir / TRUST_NAME).write_bytes(text.encode("utf-8"))
    except OSError as exc:
        return exc.strerror or str(exc)
    return None


# [L3] `.topdown/.gitignore` Ignores Everything But The Trust File: Create It, Or Append The Rules
def _keep_trust_file_tracked(ignore: Path) -> None:
    if not ignore.is_file():
        ignore.write_text(GITIGNORE_BODY, encoding="utf-8")
        return
    text = ignore.read_text(encoding="utf-8", errors="replace")
    if "!trust.toml" in {line.strip() for line in text.splitlines()}:
        return
    lead = "" if not text or text.endswith("\n") else "\n"
    ignore.write_text(text + lead + TRUST_IGNORE_RULES, encoding="utf-8")


# [L3] Root-Relative Posix Paths Of Every topdown.toml: Git's Unignored Files, Else A Pruned Walk
def _config_paths(root: Path) -> list[str]:
    if git_root_of(root) is not None:
        out, rc = _run_git(root, ("ls-files", "-co", "--exclude-standard", "-z"))
        if out is not None and rc == 0:
            names = (
                entry.decode("utf-8", errors="replace") for entry in out.split(b"\x00") if entry
            )
            return [name for name in names if PurePosixPath(name).name == CONFIG_FILENAME]
    found: list[str] = []
    for folder, dir_names, file_names in os.walk(root):
        dir_names[:] = [name for name in dir_names if not is_skipped_dir_name(name)]
        if CONFIG_FILENAME in file_names:
            found.append((Path(folder).relative_to(root) / CONFIG_FILENAME).as_posix())
    return found


# [L0] The Trust Record In Force For START (None When There Is No Trust File Or It Does Not Parse)
def read_trust(start: Path) -> TrustRecord | None:
    trust_file = find_trust_file(start)
    text = None if trust_file is None else _read_text(trust_file)
    return None if text is None else parse_trust(text)


# [L1] The Nearest `.topdown/trust.toml` At Or Above START, Never Above The Git Top-Level
def find_trust_file(start: Path) -> Path | None:
    probe = start if start.is_dir() else start.parent
    git_top = git_root_of(probe)
    if git_top is None:
        return None
    current = probe.resolve()
    if git_top not in (current, *current.parents):
        return None
    for folder in (current, *current.parents):
        candidate = folder / TRUST_DIR / TRUST_NAME
        if candidate.is_file():
            return candidate
        if folder == git_top:
            break
    return None


# [L3] A File's Text (Undecodable Bytes Replaced); None When It Cannot Be Read (Or Was Deleted)
def _read_text(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None
