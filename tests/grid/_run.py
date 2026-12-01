"""Run grid cells (in worker processes) and judge their results against the oracle."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from tests.grid import _axes, _build
from tests.grid._axes import Cell

REPO_ROOT = Path(__file__).resolve().parents[2]
# A line "names why" Stop let a finding through when it speaks of the base, the trust point, the
# remote or the config instead of staying silent.
NAMES_WHY = re.compile(
    r"trust point|trust file|trust\.toml|shares no history|comparing against|no remote"
    r"|comparison base|topdown\.toml|baseline|not a git repository|crashed|unhealthy",
    re.IGNORECASE,
)


def _child_env(extra: dict[str, str]) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT),
        "PYTHONIOENCODING": "utf-8",
        **extra,
    }


def _run(argv: list[str], repo: Path, body: dict[str, object], env: dict[str, str]) -> dict:
    proc = subprocess.run(
        [sys.executable, "-m", "topdown", *argv],
        cwd=str(repo),
        input=json.dumps(body),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_child_env(env),
        check=False,
    )
    return {"code": proc.returncode, "out": proc.stdout, "err": proc.stderr}


def _template_job(job: tuple[str, tuple[str, str, str]]) -> None:
    root, (remote, trust, head) = job
    _build.pin_environment()
    cell = Cell(remote, trust, "present", head, "same", "none")
    _build.build_template(Path(root) / "-".join((remote, trust, head)), cell)


def build_templates(root: Path, cells: list[Cell]) -> None:
    keys = sorted({_build.template_key(cell) for cell in cells})
    with ProcessPoolExecutor() as pool:
        list(pool.map(_template_job, [(str(root), key) for key in keys]))


def _cell_job(job: tuple[str, int, Cell]) -> tuple[str, dict]:
    root, index, cell = job
    _build.pin_environment()
    work = Path(root)
    template = work / "-".join(_build.template_key(cell))
    cell_dir = work / f"cell-{index}"
    try:
        repo = _build.instantiate(template, cell_dir, cell)
        env = _axes.env_for(cell, index)
        stop = _run(
            ["hook", "--event", "stop"], repo, {"hook_event_name": "Stop", "cwd": str(repo)}, env
        )
        edit = {"tool_input": {"file_path": str(repo / "a.py")}, "hookEventName": "PostToolUse"}
        hook = _run(["hook"], repo, edit, env)
        return cell.name, {"stop": stop, "hook": hook}
    finally:
        shutil.rmtree(cell_dir, ignore_errors=True)


def run_cells(root: Path, cells: list[Cell]) -> dict[str, dict]:
    build_templates(root, cells)
    jobs = [(str(root), index, cell) for index, cell in enumerate(cells)]
    with ProcessPoolExecutor() as pool:
        return dict(pool.map(_cell_job, jobs, chunksize=4))


def judge(cell: Cell, result: dict) -> list[str]:
    """The failures of one cell; empty when both assertions hold."""
    if not _axes.obligation(cell):
        return []
    failures: list[str] = []
    stop, hook = result["stop"], result["hook"]
    said = stop["out"] + stop["err"]
    if stop["code"] != 2 and not NAMES_WHY.search(said):
        failures.append(f"stop exited {stop['code']} silently: {said.strip()[:160]!r}")
    if hook["code"] == 0 and not (hook["out"] + hook["err"]).strip():
        failures.append("edit hook exited 0 with empty output on the finding's file")
    return failures
