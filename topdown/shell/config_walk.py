"""Config walk for the stop check: every topdown.toml under the git root that fails to load."""

from __future__ import annotations

import os
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.shell import runner
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.hook_basis import is_excluded


# [L1] Every topdown.toml Under The Root That Fails To Load, As A Message (Excluded Dirs Skipped)
def config_errors(root: Path) -> list[str]:
    top = root.resolve()
    errors: list[str] = []
    governing: dict[str, TopdownConfig | None] = {}
    for current, names, files in os.walk(top):
        here = Path(current)
        config = governing.get(current)
        if runner.CONFIG_FILENAME in files:
            config = _loaded_or_error(here, top, config, errors)
        names[:] = [name for name in names if _walkable(here / name, config)]
        governing.update({os.path.join(current, name): config for name in names})
    return errors


# [L2] The Config At A Directory When It Loads; Else The Inherited One, With Its Error Recorded
def _loaded_or_error(
    here: Path, top: Path, inherited: TopdownConfig | None, errors: list[str]
) -> TopdownConfig | None:
    path = here / runner.CONFIG_FILENAME
    loaded, error = runner.load_effective_config(here, path)
    if error is None:
        return loaded
    errors.append(f"{runner.relative_posix(path, top)}: {error}")
    return inherited


# [L3] A Directory The Config Walk Enters: Not Skipped, Not .git, Not Excluded
def _walkable(folder: Path, config: TopdownConfig | None) -> bool:
    if folder.name == ".git" or is_skipped_dir_name(folder.name):
        return False
    if config is None:
        return True
    return not is_excluded(runner.relative_posix(folder, Path(config.root_posix)), config)
