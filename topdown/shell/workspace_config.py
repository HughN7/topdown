"""[workspace] inheritance discovery: the workspace root topdown.toml a package config merges."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import TopdownConfig, load_config_from_toml

CONFIG_FILENAME = "topdown.toml"


class WorkspaceRaw(NamedTuple):
    """A workspace root's parsed config, the package's path under it, or why it is unreadable."""

    raw: dict[str, object] | None
    base: str
    error: str | None


# [L0] One topdown.toml Parsed Into Its Config; Its Directory Is The Governing Root
def read_config_file(config_path: Path) -> tuple[TopdownConfig, str | None]:
    root_posix = config_path.resolve().parent.as_posix()
    try:
        text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return TopdownConfig(root_posix=root_posix), f"Invalid config {config_path}: {exc}"
    workspace = workspace_raw_for(config_path)
    if workspace.error is not None:
        return TopdownConfig(root_posix=root_posix), workspace.error
    return load_config_from_toml(text, root_posix, workspace.raw, workspace.base)


# [L1] Parsed Workspace Root topdown.toml For A Package Config; raw Is None When Nothing Inherits
def workspace_raw_for(config_path: Path) -> WorkspaceRaw:
    root = workspace_root_for(config_path)
    if root is None:
        return WorkspaceRaw(None, "", None)
    workspace_file = root / CONFIG_FILENAME
    base = config_path.resolve().parent.relative_to(root).as_posix()
    try:
        return WorkspaceRaw(tomllib.loads(workspace_file.read_text(encoding="utf-8")), base, None)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return WorkspaceRaw(None, base, f"Invalid config {workspace_file}: {exc}")


# [L2] Nearest Ancestor Inside The Repository Whose topdown.toml Has An Inheriting [workspace]
def workspace_root_for(config_path: Path) -> Path | None:
    start = config_path.resolve().parent
    repo_root = _repo_root(start)
    if repo_root is None or repo_root == start:
        return None  # no repository, or the package sits at its root: no ancestor to search
    for folder in start.parents:
        candidate = folder / CONFIG_FILENAME
        raw = _raw_or_none(candidate)
        if raw is not None and declares_inheritance(raw):
            return folder
        if folder == repo_root:
            return None
    return None


# [L3] Nearest Directory At Or Above The Start That Holds A .git Entry (None Outside Repositories)
def _repo_root(start: Path) -> Path | None:
    for folder in (start, *start.parents):
        if (folder / ".git").exists():
            return folder
    return None


# [L3] The Parsed topdown.toml At A Candidate, None When Absent Or Unreadable (Not A Workspace)
def _raw_or_none(candidate: Path) -> dict[str, object] | None:
    if not candidate.is_file():
        return None
    try:
        return tomllib.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None  # an unreadable ancestor is not a workspace, so it cannot break the package


# [L3] True When Parsed topdown.toml Content Has A [workspace] Table Not Set To inherit = false
def declares_inheritance(raw: Mapping[str, object]) -> bool:
    table = raw.get("workspace")
    return isinstance(table, dict) and table.get("inherit") is not False
