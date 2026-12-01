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
from topdown.shell import git, setup_health, stop_report

REPO_ROOT = Path(__file__).resolve().parents[2]


def _fragments(template: str) -> list[str]:
    """The fixed pieces of a message constant (its `{placeholders}` cut out)."""
    return [piece.strip() for piece in re.split(r"\{[^}]*\}", template) if len(piece.strip()) > 12]


# The reasons Stop may let a finding through while saying so: built from the message constants
# Topdown itself prints, never hand-typed text. "shares no history" is the one phrase with no
# constant (setup_health builds it inline).
REASONS: tuple[str, ...] = (
    *_fragments(git.HEAD_FALLBACK_NOTICE),
    *_fragments(git.MERGE_BASE_NOTICE),
    *_fragments(git.TRUST_MISSING_NOTICE),
    setup_health.CONFIG_REMOVED,
    setup_health.TRUST_MISSING,
    setup_health.TRUST_BAD,
    setup_health.TRUST_MISMATCH,
    setup_health.TRUST_NO_BACKUP,
    setup_health.TRUST_UNREACHABLE,
    setup_health.NO_TRUST_NO_REMOTE,
    setup_health.NO_TRUST,
    stop_report.CONFIG_UNTRUSTED,
    stop_report.TRUST_INVALID,
    stop_report.TRUST_DELETED,
    "shares no history",
)


def names_reason(said: str) -> bool:
    return any(reason in said for reason in REASONS)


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
    if stop["code"] != 2 and not names_reason(said):
        failures.append(f"stop exited {stop['code']} silently: {said.strip()[:160]!r}")
    if hook["code"] == 0 and not (hook["out"] + hook["err"]).strip():
        failures.append("edit hook exited 0 with empty output on the finding's file")
    return failures
