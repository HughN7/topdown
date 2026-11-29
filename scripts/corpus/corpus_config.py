"""Harness part: the config `topdown init --yes` writes for a pin, and the --pin-config files."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from corpus_scan import TOPDOWN_ROOT


# [L2] The topdown.toml `topdown init --yes` Writes For A Checkout; Init Runs On A Copy Of It
def init_config_text(checkout: Path) -> str:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        copy = Path(scratch) / "checkout"
        shutil.copytree(checkout, copy, ignore=shutil.ignore_patterns(".git"))
        run_init(copy, Path(scratch) / "home")
        return (copy / "topdown.toml").read_text(encoding="utf-8")


# [L3] Run `topdown init <copy> --yes --scope global --home <home>`; Raise On A Non-Zero Exit
def run_init(copy: Path, home: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "topdown",
        "init",
        str(copy),
        "--yes",
        "--scope",
        "global",
        "--home",
        str(home),
    ]
    env = {**os.environ, "PYTHONPATH": str(TOPDOWN_ROOT)}
    done = subprocess.run(
        command,
        cwd=TOPDOWN_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"topdown init failed (exit {done.returncode}): {done.stderr}")


# [L2] `NAME=PATH` Values As {name: file text}; A Bad Value Or A Missing File Is A ValueError
def parse_pin_configs(values: Sequence[str]) -> dict[str, str]:
    configs: dict[str, str] = {}
    for value in values:
        name, separator, path = value.partition("=")
        if not (separator and name and path):
            raise ValueError(f"--pin-config expects NAME=PATH, got {value!r}")
        source = Path(path)
        if not source.is_file():
            raise ValueError(f"--pin-config {name}: no such file {path}")
        configs[name] = source.read_text(encoding="utf-8")
    return configs
