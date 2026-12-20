"""One-line deprecation notice for configs that still set the removed `require_tier_tags`."""

from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

from topdown.core.config_guard import has_retired_key
from topdown.core.hook_config import parse_hook_config
from topdown.shell.event_log import LOG_DIR, prepare_log_dir
from topdown.shell.runner import CONFIG_FILENAME, find_config_path
from topdown.shell.workspace_config import workspace_root_for

KEY_NAME = "require_tier_tags"
STATE_FILE = "tier-tag-notice-hash"
REMOVED_NOTICE = (
    "Topdown: `require_tier_tags` was removed: missing tags and [L1]-[L3] are no longer "
    "checked (use optional `[entry]`; `[L0]` is accepted as a legacy alias). "
    "Run `topdown config reset require_tier_tags` to remove it from topdown.toml."
)


# [entry] Notice Once Per Config Hash When Governing topdown.toml Sets `require_tier_tags`
def tier_tag_removed_notice(start: Path, config_path: Path | None = None) -> str:
    governing = config_path or find_config_path(start)
    if governing is None:
        return ""
    resolved = governing.resolve()
    digest = _config_digest(resolved)
    if digest is None:
        return ""
    if not _logging_enabled(resolved):
        return REMOVED_NOTICE
    if _already_seen(resolved.parent, digest):
        return ""
    _record_seen(resolved.parent, digest)
    return REMOVED_NOTICE


# Content Hash Of Governing Or Inherited Workspace Config Files That Set The Key, Else None
def _config_digest(governing: Path) -> str | None:
    parts: list[str] = []
    local_digest = _retired_key_digest(governing)
    if local_digest is not None:
        parts.append(local_digest)
    ws_root = workspace_root_for(governing)
    if ws_root is not None:
        ws_digest = _retired_key_digest(ws_root / CONFIG_FILENAME)
        if ws_digest is not None:
            parts.append(ws_digest)
    if not parts:
        return None
    return hashlib.sha256(":".join(parts).encode("ascii")).hexdigest()


# Whether One File Sets `require_tier_tags` Anywhere (Top Level, [thresholds], [[overrides]])
def sets_retired_tier_key(path: Path) -> bool:
    return _retired_key_digest(path) is not None


# SHA-256 Digest Of One Config File If It Sets `require_tier_tags`, Else None
def _retired_key_digest(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        content = path.read_bytes()
        raw = tomllib.loads(content.decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    if not has_retired_key(raw, KEY_NAME):
        return None
    return hashlib.sha256(content).hexdigest()


# Whether `[hook] log` Allows State Persistence For This Config (Defaults To True)
def _logging_enabled(governing: Path) -> bool:
    try:
        raw = tomllib.loads(governing.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True
    hook_cfg, _ = parse_hook_config(raw.get("hook"))
    return hook_cfg.log


# Whether This Config Digest Was Already Recorded Under `.topdown/`
def _already_seen(config_root: Path, digest: str) -> bool:
    state_path = config_root / LOG_DIR / STATE_FILE
    try:
        return state_path.read_text(encoding="utf-8").strip() == digest
    except OSError:
        return False


# Persist The Seen Digest Under `.topdown/`; Read-Only Or Missing Dir Never Crashes
def _record_seen(config_root: Path, digest: str) -> None:
    try:
        prepare_log_dir(config_root / LOG_DIR)
        (config_root / LOG_DIR / STATE_FILE).write_text(f"{digest}\n", encoding="utf-8")
    except OSError:
        # Read-only or missing `.topdown/`: still emit the notice without crashing.
        return
