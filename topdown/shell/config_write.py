"""Atomic writes of topdown.toml: a temp file beside the real one, then one os.replace."""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
from pathlib import Path


# [L1] Replace The File's Text In One Step: A Temp File Beside The Real One (Symlinks Are
# Followed), Then os.replace; A Failed Write Removes The Temp And Leaves The Old File As It Was
def write_atomically(toml_path: Path, text: str) -> None:
    target = toml_path.resolve()
    temp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        _write_temp(temp, text, target)
        os.replace(temp, target)
    except OSError:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise


# [L2] Why An Existing File Must Not Be Replaced (None When It Can Be): os.replace would
# Overwrite A Read-Only File, So Its Mode Is Checked First
def unwritable_reason(toml_path: Path) -> str | None:
    if toml_path.exists() and not os.access(toml_path, os.W_OK):
        return "it is read-only"
    return None


# [L3] Write The Temp File Exclusively, Without Newline Translation, Then Give It The Old Mode
def _write_temp(temp: Path, text: str, target: Path) -> None:
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    if target.exists():
        os.chmod(temp, stat.S_IMODE(target.stat().st_mode))
