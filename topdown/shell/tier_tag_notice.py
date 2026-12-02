"""One-line upgrade notice for projects whose topdown.toml never sets require_tier_tags."""

from __future__ import annotations

import re
from pathlib import Path

from topdown.shell.git import git_root_of
from topdown.shell.runner import CONFIG_FILENAME, find_config_path

KEY_LINE = re.compile(r"^\s*require_tier_tags\s*=", re.MULTILINE)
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
    return "" if _key_is_set(governing.resolve()) else UPGRADE_NOTICE


# [L2] Whether The Governing File Or A Config Above It (Up To The Git Root) Sets The Key
def _key_is_set(governing: Path) -> bool:
    top = git_root_of(governing.parent)
    for folder in (governing.parent, *governing.parent.parents):
        if _sets_key(folder / CONFIG_FILENAME):
            return True
        if folder == top:
            break
    return False


# [L3] Whether One File sets the key; An Unreadable File Counts As Set (Stay Silent)
def _sets_key(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        return KEY_LINE.search(path.read_text(encoding="utf-8")) is not None
    except (OSError, UnicodeDecodeError):
        return True
