"""One setup health check: what a healthy Topdown setup is, and the base it gives.

Healthy means a usable base exists (a remote default branch that shares history with HEAD, or a
valid trust point that git holds a copy of), and `topdown.toml` is still there if git shows
Topdown was set up here before. Anything else is unhealthy; Stop blocks and `topdown doctor` says
why. Repos that never used Topdown are not judged.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from topdown.core.trust_point import TrustRecord, parse_trust
from topdown.shell.git import (
    TRUST_MISSING_NOTICE,
    BaseRef,
    remote_base_of,
    remote_names,
    resolve_base_ref,
    trust_base_of,
)
from topdown.shell.runner import find_config_path
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, has_config, root_trust
from topdown.shell.trust_ref import (
    is_shallow,
    other_copies,
    read_backup,
    setup_existed,
    trust_existed,
)

STRICT_BASE = BaseRef(None, "trust", "")  # no base: every file counts as new
CONFIG_REMOVED = (
    "topdown.toml was removed (git shows it existed before); "
    "if it was committed, restore it with git checkout -- topdown.toml; "
    "otherwise a human runs topdown init --force (Claude Code asks for approval)"
)
TRUST_MISSING = "trust point missing (it existed before)"
TRUST_BAD = "trust file is invalid or was changed by hand"
TRUST_MISMATCH = "trust file does not match its git backup"
TRUST_NO_BACKUP = "trust file has no git backup for this checkout"
TRUST_UNREACHABLE = "trust point commit is not in this history"
NO_TRUST_NO_REMOTE = "no remote and no trust point"
NO_TRUST = "no trust point"
NO_TRUST_NO_ORIGIN = "no trust point; remotes exist but none is named origin"
NO_TRUST_ORIGIN_NO_BRANCH = (
    "origin has no main or master branch fetched and no trust point exists; "
    "fetch origin's main or master, or a human runs `topdown trust`"
)
TRUST_OTHER_WORKTREE = (
    "trust point exists in another worktree but is not committed here; commit .topdown/trust.toml"
)


@dataclass(frozen=True)
class Health:
    ok: bool
    base: BaseRef
    problems: tuple[str, ...] = ()


# [L0] The Setup's Health: Whether A Usable Base Exists, Whether Its Config Survived, And The Base
def setup_health(git_root: Path) -> Health:
    config_here = has_config(git_root) or find_config_path(git_root) is not None
    remote, remote_ref = remote_base_of(git_root)
    if remote is not None and config_here:
        return Health(True, remote)
    backup = read_backup(git_root)
    record = root_trust(git_root)
    key = (record.commit, record.config_hash) if record is not None else ("", "")
    held = record is not None and (  # a copy git holds: this or any worktree's backup, or HEAD
        _same(backup, key) or any(_same(text, key) for text in other_copies(git_root))
    )
    trust = _valid_trust(git_root, record) if held else None
    usable = remote or trust
    if not config_here and not setup_existed(git_root, backup):
        return Health(True, usable or resolve_base_ref(git_root))  # never set up: not judged
    problems: list[str] = []
    if usable is None:
        problems.extend(_no_base_problems(git_root, (record, backup, held), remote_ref))
    if not config_here:
        problems.append(CONFIG_REMOVED)
    return Health(not problems, usable or STRICT_BASE, tuple(problems))


# [L3] Whether A Trust Text Parses To The Same Commit And Config Hash
def _same(text: str | None, key: tuple[str, str]) -> bool:
    stored = parse_trust(text) if text else None
    return stored is not None and (stored.commit, stored.config_hash) == key


# [L2] The Trust Base For A Held Record (Shallow Clone: HEAD When The Trust Commit Is Cut Off)
def _valid_trust(git_root: Path, record: TrustRecord | None) -> BaseRef | None:
    if record is None:
        return None
    base = trust_base_of(git_root, record.commit)
    if base is None and is_shallow(git_root):  # the trust commit may be cut off: HEAD, not a block
        return BaseRef(
            "HEAD", "head", "HEAD", TRUST_MISSING_NOTICE.format(commit=record.commit[:12])
        )
    return base


# [L1] Why Neither A Remote Base Nor A Valid Trust Point Exists, One Plain Line Per Cause
def _no_base_problems(
    git_root: Path, trust: tuple[TrustRecord | None, str | None, bool], remote_ref: str | None
) -> list[str]:
    record, backup, held = trust
    lines: list[str] = []
    if remote_ref is not None:
        lines.append(f"remote '{remote_ref.split('/')[0]}' shares no history with this branch")
    file_exists = (git_root / TRUST_DIR / TRUST_NAME).exists()
    if record is not None:
        lines.append(_record_problem(held, backup))
    elif file_exists:
        lines.append(TRUST_BAD)
    elif trust_existed(git_root, backup):
        lines.append(TRUST_MISSING)
    elif other_copies(git_root):  # only another worktree's backup ref holds the record
        lines.append(TRUST_OTHER_WORKTREE)
    else:
        lines.append(_no_trust_line(git_root, remote_ref))
    return lines


# [L2] The Line For A Missing Trust Point When No Remote Base Was Found: Which Remote Fact Holds
def _no_trust_line(git_root: Path, remote_ref: str | None) -> str:
    if remote_ref is not None:
        return NO_TRUST
    remotes = remote_names(git_root)
    if "origin" in remotes:  # origin is there, but none of its default branches was fetched
        return NO_TRUST_ORIGIN_NO_BRANCH
    if remotes:
        return NO_TRUST_NO_ORIGIN
    return NO_TRUST_NO_REMOTE


# [L3] The Cause When A Well-Formed Trust File Is Not Usable: No Matching Copy, Or A Lost Commit
def _record_problem(held: bool, backup: str | None) -> str:
    if held:
        return TRUST_UNREACHABLE
    return TRUST_NO_BACKUP if backup is None else TRUST_MISMATCH
