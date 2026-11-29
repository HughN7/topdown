"""[workspace] inheritance discovery: the workspace root topdown.toml a package config merges."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

CONFIG_FILENAME = "topdown.toml"


class WorkspaceRaw(NamedTuple):
    """A workspace root's parsed config, the package's path under it, or why it is unreadable."""

    raw: dict[str, object] | None
    base: str
    error: str | None


# [L0] Parsed Workspace Root topdown.toml For A Package Config; raw Is None When Nothing Inherits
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


# [L1] Nearest Ancestor Inside The Repository Whose topdown.toml Has An Inheriting [workspace]
def workspace_root_for(config_path: Path) -> Path | None:
    start = config_path.resolve().parent
    repo_root = _repo_root(start)
    if repo_root is None or repo_root == start:
        return None  # no repository, or the package sits at its root: no ancestor to search
    for folder in start.parents:
        candidate = folder / CONFIG_FILENAME
        if candidate.is_file() and _declares_inheritance(candidate):
            return folder
        if folder == repo_root:
            return None
    return None


# [L2] Nearest Directory At Or Above The Start That Holds A .git Entry (None Outside Repositories)
def _repo_root(start: Path) -> Path | None:
    for folder in (start, *start.parents):
        if (folder / ".git").exists():
            return folder
    return None


# [L2] True When A topdown.toml Has A [workspace] Table Not Set To inherit = false
def _declares_inheritance(candidate: Path) -> bool:
    try:
        raw = tomllib.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False  # an unreadable ancestor is not a workspace, so it cannot break the package
    return declares_inheritance(raw)


# [L3] True When Parsed topdown.toml Content Has A [workspace] Table Not Set To inherit = false
def declares_inheritance(raw: Mapping[str, object]) -> bool:
    table = raw.get("workspace")
    return isinstance(table, dict) and table.get("inherit") is not False
