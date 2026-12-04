"""One setup health check: what a healthy Topdown setup is, and the base it gives.

Healthy means `topdown.toml` is still present if git history shows Topdown was set up here
before; the base is the remote default branch merge-base when available, else `HEAD`. Repos that
never used Topdown are not judged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.git import BaseRef, _z_entries, resolve_base_ref, run_git
from topdown.shell.runner import CONFIG_FILENAME, find_config_path

STRICT_BASE = BaseRef(None, "head", "")  # no base: every file counts as new
CONFIG_REMOVED = (
    "topdown.toml was removed (git shows it existed before); "
    "if it was committed, restore it with git checkout -- topdown.toml; "
    "otherwise a human runs topdown init --force"
)
_CONFIG_PATH = ":(glob)**/topdown.toml"


@dataclass(frozen=True)
class Health:
    ok: bool
    base: BaseRef
    problems: tuple[str, ...] = ()


# [L0] The Setup's Health: Whether Its Config Survived, And The Base To Compare Against
def setup_health(git_root: Path) -> Health:
    config_here = has_config(git_root) or find_config_path(git_root) is not None
    base = resolve_base_ref(git_root)
    if config_here:
        return Health(True, base)
    out, rc = run_git(git_root, ("log", "-1", "--format=%H", "HEAD", "--", _CONFIG_PATH))
    if rc != 0 or not (out and out.strip()):
        return Health(True, base)
    usable = base if base.source == "remote" else STRICT_BASE
    return Health(False, usable, (CONFIG_REMOVED,))


# [L1] Whether Any topdown.toml Exists Under ROOT (Not Only At Its Top)
def has_config(root: Path) -> bool:
    return any((root / rel).is_file() for rel in _config_paths(root))


# [L2] Root-Relative Posix Paths Of Every topdown.toml: Git's Unignored Files, Else A Pruned Walk
def _config_paths(root: Path) -> list[str]:
    out, rc = run_git(root, ("ls-files", "-co", "--exclude-standard", "-z"))
    if out is not None and rc == 0:
        return [name for name in _z_entries(out) if PurePosixPath(name).name == CONFIG_FILENAME]
    found: list[str] = []
    for folder, dir_names, file_names in os.walk(root):
        dir_names[:] = [name for name in dir_names if not is_skipped_dir_name(name)]
        if CONFIG_FILENAME in file_names:
            found.append((Path(folder).relative_to(root) / CONFIG_FILENAME).as_posix())
    return found
