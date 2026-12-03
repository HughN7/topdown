"""One-line upgrade notice for projects whose topdown.toml never sets require_tier_tags."""

from __future__ import annotations

import tomllib
from functools import partial
from pathlib import Path

from topdown.shell.git import git_root_of
from topdown.shell.hook_basis import basis_for
from topdown.shell.runner import CONFIG_FILENAME, find_config_path
from topdown.shell.workspace_config import read_config_file

KEY_NAME = "require_tier_tags"
UPGRADE_NOTICE = (
    "Topdown: tier-tag comments are now optional. This project's topdown.toml does not set "
    "require_tier_tags, which used to default to true, so missing tags are no longer reported. "
    "To keep requiring them, add `require_tier_tags = true` under [thresholds]."
)


# [L0] The Notice When A Governing topdown.toml Exists And No Config Above It Sets The Key, Else ""
def tier_tag_default_notice(start: Path, config_path: Path | None = None) -> str:
    governing = config_path or find_config_path(start)
    if governing is None:
        return ""
    if _key_is_set(governing.resolve()):
        return ""
    return "" if _hooks_require_tags(governing.resolve()) else UPGRADE_NOTICE


# [L2] Whether The Hooks Judge Tags As Required At The Root: The Approved Or The On-Disk Config
def _hooks_require_tags(governing: Path) -> bool:
    config, error = read_config_file(governing)
    if error is not None:
        return True  # Why: a config that does not load makes no claim either way
    basis = basis_for(governing, config)
    return basis.baseline.thresholds.require_tier_tags or basis.current.thresholds.require_tier_tags


# [L2] Whether The Governing File Or A Config Above It (Up To The Git Root) Sets The Key
def _key_is_set(governing: Path) -> bool:
    top = git_root_of(governing.parent)
    for folder in (governing.parent, *governing.parent.parents):
        if sets_tier_key(folder / CONFIG_FILENAME):
            return True
        if folder == top:
            break
    return False


# [L3] Whether One File Sets A Key Under [thresholds] (Parsed, Not Matched Line By Line); An
# Unreadable Or Unparsable File Counts As Set (Stay Silent)
def sets_threshold_key(path: Path, key: str) -> bool:
    if not path.is_file():
        return False
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True
    thresholds = raw.get("thresholds")
    return isinstance(thresholds, dict) and key in thresholds


# The tier-tag form of the check above
sets_tier_key = partial(sets_threshold_key, key=KEY_NAME)
