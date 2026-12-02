"""Mutation smoke runner: plant one small bug per mutant in a scratch copy and see if a test fails.

Each mutant names a file under topdown/, the exact snippet to replace (it must occur exactly once,
else the mutant is "stale") and the test modules to run. The working tree is never touched: every
run copies the repo into a temp dir, applies the replacement there and runs `unittest` in the copy.
A mutant is killed when any test fails or errors that also passes on the unmutated copy.
See README.md. Exit 0 for a report run; `--require-killers N` exits 1 if any mutant has fewer.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import NamedTuple

from mutate_core import (
    ALL_TESTS,
    Mutant,
    MutantResult,
    apply_snippet,
    below_required,
    classify_run,
    dotted_module,
    is_path_spec,
    parse_failures,
    parse_mutant_files,
    render_table,
    results_json,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MUTANTS_DIR = Path(__file__).with_name("mutants")
COPIED = (
    "topdown",
    "tests",
    "core",
    "languages",
    "zones",
    "guides",
    "skills",
    "evals",
    "examples",
    "scripts",
    ".github",
    "pyproject.toml",
    "topdown.toml",
    "AGENTS.md",
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
)
DEFAULT_TIMEOUT_S = 600
BASELINE_ID = "baseline"


class Job(NamedTuple):
    """One scratch run: a mutant (or None for the unmutated baseline) and the tests to run."""

    ident: str
    mutant: Mutant | None
    tests: tuple[str, ...]
    timeout: int


class RunOutcome(NamedTuple):
    failing: tuple[str, ...]
    returncode: int
    timed_out: bool
    stale: bool


# [L0] Parse Arguments, Run The Selected Mutants And Print The Report
def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    mutants = _selected(load_mutants(), args)
    stale = _stale_ids(mutants)
    live = [mutant for mutant in mutants if mutant.ident not in stale]
    if args.check:
        _report(_check_results(mutants, stale), as_json=args.json)
        return 1 if stale else 0
    outcomes = _run_all(live, jobs=args.jobs, timeout=args.timeout)
    results = _results(mutants, stale, outcomes)
    _report(results, as_json=args.json)
    return _exit_code(results, args.require_killers)


# [L2] Every Mutant Table File In The Directory, Parsed And Checked (Sorted By Id)
def load_mutants(directory: Path = MUTANTS_DIR) -> list[Mutant]:
    files = [(path.stem, _read_toml(path)) for path in sorted(directory.glob("*.toml"))]
    return parse_mutant_files(files)


# [L3] One Table File Read As TOML; A Syntax Error Is Re-raised With The File Name
def _read_toml(path: Path) -> dict[str, object]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path.name}: {error}") from error


# [L3] The Command-Line Parser
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Plant one-line bugs and see which tests notice.")
    parser.add_argument("--only", help="comma-separated mutant ids to run")
    parser.add_argument("--jobs", type=int, default=1, help="mutants run in parallel (default 1)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S, help="seconds per run")
    parser.add_argument("--json", action="store_true", help="print JSON instead of the table")
    parser.add_argument("--check", action="store_true", help="only check each snippet occurs once")
    parser.add_argument("--require-killers", type=int, default=0, metavar="N")
    return parser


# [L2] The Mutants Picked By --only (All When Absent); An Unknown Id Raises
def _selected(mutants: list[Mutant], args: argparse.Namespace) -> list[Mutant]:
    if not args.only:
        return mutants
    wanted = [name.strip() for name in args.only.split(",") if name.strip()]
    unknown = set(wanted) - {mutant.ident for mutant in mutants}
    if unknown:
        raise SystemExit(f"unknown mutant id(s): {', '.join(sorted(unknown))}")
    return [mutant for mutant in mutants if mutant.ident in wanted]


# [L2] Ids Whose File Is Missing Or Whose Snippet Does Not Occur Exactly Once
def _stale_ids(mutants: Sequence[Mutant]) -> set[str]:
    stale: set[str] = set()
    for mutant in mutants:
        path = REPO_ROOT / mutant.file
        source = path.read_text(encoding="utf-8") if path.is_file() else ""
        if apply_snippet(source, mutant.original, mutant.replacement) is None:
            stale.add(mutant.ident)
    return stale


# [L1] Run The Baseline Of Each Distinct Test List, Then Every Mutant, In A Process Pool
def _run_all(mutants: Sequence[Mutant], *, jobs: int, timeout: int) -> dict[str, RunOutcome]:
    distinct = list(dict.fromkeys(mutant.tests for mutant in mutants))
    base_jobs = [Job(_baseline_id(tests), None, tests, timeout) for tests in distinct]
    mutant_jobs = [Job(mutant.ident, mutant, mutant.tests, timeout) for mutant in mutants]
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        done = list(pool.map(run_job, [*base_jobs, *mutant_jobs]))
    return {
        job.ident: outcome for job, outcome in zip([*base_jobs, *mutant_jobs], done, strict=True)
    }


# [L1] Run One Job In A Scratch Copy Of The Repo (The Working Tree Is Never Written)
def run_job(job: Job) -> RunOutcome:
    with tempfile.TemporaryDirectory(prefix="topdown-mutate-") as scratch:
        scratch_root = Path(scratch)
        _copy_repo(scratch_root)
        if job.mutant is not None and not _plant(scratch_root, job.mutant):
            return RunOutcome((), 0, False, True)
        return _run_tests(scratch_root, _test_args(scratch_root, job.tests), job.timeout)


# [L2] Copy The Directories And Files The Tests Read (Bytecode Excluded) Into The Scratch Dir
def _copy_repo(scratch_root: Path) -> None:
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", ".venv", ".topdown")
    for name in COPIED:
        source = REPO_ROOT / name
        if source.is_dir():
            shutil.copytree(source, scratch_root / name, symlinks=True, ignore=skip)
        elif source.is_file():
            shutil.copy2(source, scratch_root / name)


# [L2] Apply The Mutant's Replacement To Its File In The Scratch Copy; False When It Is Stale
def _plant(scratch_root: Path, mutant: Mutant) -> bool:
    target = scratch_root / mutant.file
    if not target.is_file():
        return False
    changed = apply_snippet(target.read_text(encoding="utf-8"), mutant.original, mutant.replacement)
    if changed is None:
        return False
    target.write_text(changed, encoding="utf-8")
    return True


# [L2] The unittest Arguments: Dotted Modules (Path Globs Expanded In The Copy), Or Discovery
def _test_args(scratch_root: Path, tests: Sequence[str]) -> list[str]:
    if ALL_TESTS in tests:
        return ["discover", "-s", "tests", "-p", "test_*.py"]
    modules: list[str] = []
    for spec in tests:
        if not is_path_spec(spec):
            modules.append(spec)
            continue
        found = sorted(scratch_root.glob(spec))
        modules.extend(dotted_module(path.relative_to(scratch_root).as_posix()) for path in found)
    return list(dict.fromkeys(modules))


# [L2] Run unittest In The Scratch Copy; The Copy (Not The Install) Wins On sys.path
def _run_tests(scratch_root: Path, args: list[str], timeout: int) -> RunOutcome:
    env = {**os.environ, "PYTHONPATH": str(scratch_root), "PYTHONDONTWRITEBYTECODE": "1"}
    command = [sys.executable, "-m", "unittest", *args]
    try:
        done = subprocess.run(
            command, cwd=scratch_root, env=env, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return RunOutcome((), 1, True, False)
    return RunOutcome(parse_failures(done.stderr + done.stdout), done.returncode, False, False)


# [L1] One Result Per Mutant From Its Run And The Baseline Run Of The Same Test List
def _results(
    mutants: Sequence[Mutant], stale: set[str], outcomes: dict[str, RunOutcome]
) -> list[MutantResult]:
    results: list[MutantResult] = []
    for mutant in mutants:
        outcome = outcomes.get(mutant.ident)
        if mutant.ident in stale or outcome is None or outcome.stale:
            results.append(MutantResult(mutant.ident, "stale", (), mutant.description))
            continue
        base = outcomes[_baseline_id(mutant.tests)]
        status, killers = classify_run(
            outcome.failing,
            base.failing,
            returncode=outcome.returncode,
            timed_out=outcome.timed_out,
        )
        results.append(MutantResult(mutant.ident, status, killers, mutant.description))
    return results


# [L3] Key Of The Baseline Run For One Test List
def _baseline_id(tests: tuple[str, ...]) -> str:
    return f"{BASELINE_ID}:{'|'.join(tests)}"


# [L3] Results Of A --check Run: Stale Or ok (Nothing Was Run)
def _check_results(mutants: Sequence[Mutant], stale: set[str]) -> list[MutantResult]:
    return [
        MutantResult(mutant.ident, "stale" if mutant.ident in stale else "ok", ())
        for mutant in mutants
    ]


# [L3] Print The Table, Or The JSON When Asked
def _report(results: Sequence[MutantResult], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(results_json(results), indent=2))
        return
    print(render_table(results))


# [L3] 1 When --require-killers is set and a mutant has fewer killers; else 0
def _exit_code(results: Sequence[MutantResult], required: int) -> int:
    if required <= 0:
        return 0
    return 1 if any(below_required(item, required) for item in results) else 0


if __name__ == "__main__":
    sys.exit(main())
