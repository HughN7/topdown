"""Gather the approval facts for one topdown.toml from git and the hooks' own basis (shell)."""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

from topdown.core.config_approval import (
    NO_GIT,
    NO_GIT_TOOL,
    ApprovalFacts,
    approval_state,
    approval_text,
)
from topdown.shell.git import blob_text, git_root_of, is_git_ignored, probe_dir_of
from topdown.shell.hook_basis import HookBasis, basis_for
from topdown.shell.workspace_config import CONFIG_FILENAME, read_config_file


# [L0] (State, Line) For The topdown.toml At config_path; ("", "") When It Cannot Be Judged
def approval_report(config_path: Path | None) -> tuple[str, str]:
    if config_path is None or not config_path.is_file():
        return "", ""
    config, error = read_config_file(config_path)
    if error is not None:
        return "", ""  # an unusable file is reported by the config checks, not judged here
    top = git_root_of(probe_dir_of(config_path.parent))
    if top is None:
        state = NO_GIT if shutil.which("git") else NO_GIT_TOOL
        facts = ApprovalFacts(False, "same", "none", False, False, False, False)
        return state, approval_text(state, facts, "")
    basis = basis_for(config_path, config)
    facts = _facts(config_path, top, basis)
    state = approval_state(facts)
    source = _plain_source(basis.origin, basis.base.source)
    return state, approval_text(state, facts, source)


# [L2] Where The Config The Hooks Use Lives, In Words A Human Reads (No Hook Jargon)
def _plain_source(origin: str, base_source: str) -> str:
    if origin == "trust" or base_source == "trust":
        return "the copy `topdown trust` recorded"
    if origin == "base" and base_source == "remote":
        return "the base branch on the remote"
    if origin == "defaults":
        return "the built-in defaults"
    return "the last commit (HEAD)"


# [L1] The Facts: Git Ignore And HEAD Content For The File, Plus The Basis Comparison
def _facts(config_path: Path, top: Path, basis: HookBasis) -> ApprovalFacts:
    rel = config_path.resolve().relative_to(top.resolve()).as_posix()
    head = blob_text(top, "HEAD", rel)
    try:
        disk = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        disk = None
    return ApprovalFacts(
        has_git=True,
        origin=basis.origin,
        base_source=basis.base.source,
        ignored=is_git_ignored(config_path.parent, CONFIG_FILENAME),
        in_head=head is not None,
        matches_head=head is not None and head == disk,
        same_as_approved=replace(basis.baseline, root_posix="", notices=())
        == replace(basis.current, root_posix="", notices=()),  # the rule-relevant fields
    )
