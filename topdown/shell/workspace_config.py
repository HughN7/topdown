"""[workspace] inheritance discovery: the workspace root topdown.toml a package config merges."""

from __future__ import annotations

import tomllib
from pathlib import Path

CONFIG_FILENAME = "topdown.toml"


# [L0] Parsed Workspace Root topdown.toml For A Package Config; (None, None) When Nothing Inherits
def workspace_raw_for(config_path: Path) -> tuple[dict[str, object] | None, str | None]:
    root = workspace_root_for(config_path)
    if root is None:
        return None, None
    workspace_file = root / CONFIG_FILENAME
    try:
        return tomllib.loads(workspace_file.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, f"Invalid config {workspace_file}: {exc}"


# [L1] Nearest Ancestor Directory Whose topdown.toml Has An Inheriting [workspace] Table
def workspace_root_for(config_path: Path) -> Path | None:
    for folder in config_path.resolve().parent.parents:
        candidate = folder / CONFIG_FILENAME
        if candidate.is_file() and _declares_inheritance(candidate):
            return folder
    return None


# [L2] True When A topdown.toml Has A [workspace] Table Not Set To inherit = false
def _declares_inheritance(candidate: Path) -> bool:
    try:
        raw = tomllib.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True  # kept, so that workspace_raw_for reports the unreadable file
    table = raw.get("workspace")
    return isinstance(table, dict) and table.get("inherit") is not False
