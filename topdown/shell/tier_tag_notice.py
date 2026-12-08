"""One-line deprecation notice for configs that still set the removed `require_tier_tags`."""

from __future__ import annotations

import tomllib
from pathlib import Path

from topdown.core.config_guard import has_retired_key
from topdown.shell.runner import CONFIG_FILENAME, find_config_path
from topdown.shell.workspace_config import workspace_root_for

KEY_NAME = "require_tier_tags"
REMOVED_NOTICE = (
    "Topdown: `require_tier_tags` was removed: missing tags and [L1]-[L3] are no longer "
    "checked (use optional `[entry]`; `[L0]` is accepted as a legacy alias). "
    "Delete the line from topdown.toml."
)


# [entry] Notice When Governing topdown.toml (Or Workspace Root) Sets `require_tier_tags`
def tier_tag_removed_notice(start: Path, config_path: Path | None = None) -> str:
    governing = config_path or find_config_path(start)
    if governing is None:
        return ""
    return REMOVED_NOTICE if _key_is_set(governing.resolve()) else ""


# Whether The Governing File Or Its Inherited Workspace Root topdown.toml Sets The Key
def _key_is_set(governing: Path) -> bool:
    if sets_retired_tier_key(governing):
        return True
    ws_root = workspace_root_for(governing)
    return ws_root is not None and sets_retired_tier_key(ws_root / CONFIG_FILENAME)


# Whether One File Sets `require_tier_tags` Anywhere (Top Level, [thresholds], [[overrides]])
def sets_retired_tier_key(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return has_retired_key(raw, KEY_NAME)
