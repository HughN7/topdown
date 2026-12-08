"""Which project's `.topdown/` log `report` and `triage` use for the path they were given."""

from __future__ import annotations

from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.shell.git import git_root_of
from topdown.shell.runner import find_config_path


# [entry] The Folder Holding A Project's Log: Its topdown.toml's; Without One, The Current Folder
# When
# START Lies In It And In The Same Repository (Where Its Hooks Ran), Else START's Git Root Or START
def log_root(config: TopdownConfig, start: Path) -> Path:
    if find_config_path(start) is not None:
        return Path(config.root_posix)
    cwd = Path.cwd().resolve()
    git_root = git_root_of(start)
    if start.is_relative_to(cwd) and git_root_of(cwd) == git_root:
        return cwd
    return git_root or start
