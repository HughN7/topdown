"""Harness part: scanning the pinned repos with Topdown.

Covers fetch, checkout checks, findings, kloc and rates.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from corpus_pins import LANGUAGE_EXTENSIONS, Pin

from topdown.shell.discovery import collect_supported_files

HARNESS_DIR = Path(__file__).resolve().parent
TOPDOWN_ROOT = HARNESS_DIR.parents[1]
CORPUS_ENV = "TOPDOWN_CORPUS_DIR"
DEFAULT_CORPUS_DIR = Path.home() / "Documents" / "GitHub" / "topdown-corpus"
NEUTRAL_CONFIG = "require_tier_tags = false\n"
# Written into a pin's checkout for the length of its scan when the pin has its own config.
HARNESS_CONFIG_NAME = ".topdown-harness.toml"
# Topdown's parse-error text starts with `path:line: ...` or `path: ...`; the path is the group.
PARSE_ERROR_PATH = re.compile(r"^(?P<path>.+?)(?::\d+)?: ")


class PinScan(NamedTuple):
    pin_name: str
    language: str
    rows: list[dict[str, object]]
    kloc: float
    unparsed: list[str]  # repo-relative files Topdown only partly parsed; kept in kloc and findings
    held_out: bool = False  # measured and reported, never gates or feeds ceilings/floors


class Measure(NamedTuple):
    counts: Counter[str]
    kloc: float
    unparsed: int


class TopdownRun(NamedTuple):
    rows: list[dict[str, object]]  # violation rows, each with an absolute `file`
    parse_errors: list[str]  # absolute paths of files Topdown could not fully parse


# [L2] Make One Pin's Checkout Sit At Its SHA (Shallow Fetch By SHA; Skipped When Already There)
def fetch_pin(pin: Pin, root: Path) -> str:
    target = root / pin.repo_dir
    has_git = (target / ".git").exists()
    head = git(["rev-parse", "--verify", "-q", "HEAD"], target, check=False) if has_git else ""
    if head == pin.sha:
        return f"{pin.name}: already at {pin.sha[:12]}"
    target.mkdir(parents=True, exist_ok=True)
    git(["init", "--quiet"], target)
    if not git(["remote"], target):
        git(["remote", "add", "origin", pin.url], target)
    git(["fetch", "--quiet", "--depth", "1", "origin", pin.sha], target)
    git(
        ["-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", "FETCH_HEAD"], target
    )
    return f"{pin.name}: fetched {pin.sha[:12]} into {target}"


# [L0] Verify Every Pin's Checkout, Then Scan Each Pin In Turn (An init Pin Needs Its Config First)
def scan_all(
    pins: Sequence[Pin],
    root: Path,
    pin_configs: Mapping[str, str] | None = None,
    default_config: str | None = None,
) -> list[PinScan]:
    configs = pin_configs or {}
    for pin in pins:
        if pin.config == "init" and pin.name not in configs:
            raise RuntimeError(
                f"{pin.name}: pin uses an init config; pass --pin-config {pin.name}=PATH "
                "(write it with init-config)"
            )
    scans: list[PinScan] = []
    for pin in pins:
        verify_checkout(pin, root)
        scans.append(scan_pin(pin, root, configs.get(pin.name, default_config)))
    return scans


# [L1] Topdown Findings (Repo-Relative Path, Pin Name) Plus Non-Blank Kloc For One Pin
def scan_pin(pin: Pin, root: Path, config_text: str | None = None) -> PinScan:
    checkout = (root / pin.repo_dir).resolve()
    paths = [checkout / sub for sub in pin.paths]
    extensions = LANGUAGE_EXTENSIONS[pin.language]
    run = run_pin(paths, checkout, config_text)
    rows = [
        {**row, "pin": pin.name, "path": Path(str(row["file"])).relative_to(checkout).as_posix()}
        for row in run.rows
        if Path(str(row["file"])).suffix in extensions
    ]
    kloc = count_kloc(paths, extensions)
    if kloc <= 0:
        raise RuntimeError(f"{pin.name}: no {pin.language} files under {list(pin.paths)}")
    unparsed = [
        Path(path).relative_to(checkout).as_posix()
        for path in run.parse_errors
        if Path(path).suffix in extensions
    ]
    total_files = count_files(paths, extensions)
    if len(unparsed) >= total_files:
        raise RuntimeError(
            f"{pin.name}: 0 of {total_files} {pin.language} files parsed "
            "(grammar failure?); refusing to report rates measured on nothing"
        )
    return PinScan(pin.name, pin.language, rows, kloc, unparsed, pin.held_out)


# [L2] Topdown's Run On One Pin's Paths: Neutral Config In A Scratch Directory, Or `config_text`
# Written Into The Checkout For The Run Only; Envelope Paths Resolve Against Whichever Holds It
def run_pin(paths: Sequence[Path], checkout: Path, config_text: str | None) -> TopdownRun:
    if config_text is None:
        with tempfile.TemporaryDirectory() as scratch:
            # Topdown reports paths relative to the config's directory, so resolve them in there.
            config_dir = Path(scratch)
            config = config_dir / "topdown.toml"
            config.write_text(NEUTRAL_CONFIG, encoding="utf-8")
            return read_envelope(run_topdown(paths, config), config_dir)
    config = checkout / HARNESS_CONFIG_NAME
    config.write_text(config_text, encoding="utf-8")
    try:
        return read_envelope(run_topdown(paths, config), checkout)
    finally:
        config.unlink()


# [L2] Split Scans Into (Tuning, Held-Out); Only Tuning Scans Feed Ceilings, Floors And compare
def split_scans(scans: Sequence[PinScan]) -> tuple[list[PinScan], list[PinScan]]:
    tuning = [scan for scan in scans if not scan.held_out]
    return tuning, [scan for scan in scans if scan.held_out]


# [L1] Totals And Per-Kloc Rates For A Group Of Scans
def measured(scans: Sequence[PinScan]) -> tuple[dict[str, Measure], dict[str, dict[str, float]]]:
    totals = totals_by_language(scans)
    return totals, language_rates(totals)


# [L2] Sum Findings And Kloc Across Pins That Share A Language (Swift = ghostty, IceCubes, isowords)
def totals_by_language(scans: Sequence[PinScan]) -> dict[str, Measure]:
    totals: dict[str, Measure] = {}
    for scan in scans:
        previous = totals.get(scan.language, Measure(Counter(), 0.0, 0))
        counts = Counter(rule_key_of(row) for row in scan.rows)
        unparsed = previous.unparsed + len(scan.unparsed)
        totals[scan.language] = Measure(
            previous.counts + counts, previous.kloc + scan.kloc, unparsed
        )
    return totals


# [L3] Run Topdown's JSON Check On Paths Under The Config At config_path; Return Its stdout
def run_topdown(paths: Sequence[Path], config_path: Path) -> str:
    command = [
        sys.executable,
        "-m",
        "topdown",
        "check",
        "--json",
        "--config",
        str(config_path),
        *map(str, paths),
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
    if not done.stdout.strip():
        raise RuntimeError(f"topdown printed no JSON (exit {done.returncode}): {done.stderr}")
    return done.stdout


# [L3] Split Topdown's JSON Envelope Into Violation Rows And Unparsed Files (Absolute Paths)
def read_envelope(stdout: str, base: Path) -> TopdownRun:
    envelope = json.loads(stdout)
    rows = [
        {**row, "file": str((base / str(row["path"])).resolve())} for row in envelope["violations"]
    ]
    unparsed: list[str] = []
    for message in envelope.get("parse_errors", []):
        # Parse-error text starts with `path:line: ...` or `path: ...`; the path is the group.
        match = PARSE_ERROR_PATH.match(str(message))
        if match is None:
            raise RuntimeError(f"unrecognised Topdown parse-error message: {message!r}")
        unparsed.append(str((base / match.group("path")).resolve()))
    return TopdownRun(rows, list(dict.fromkeys(unparsed)))


# [L3] Number Of Files Topdown's Discovery Scans With One Of The Extensions
def count_files(paths: Sequence[Path], extensions: tuple[str, ...]) -> int:
    targets, _ = collect_supported_files([str(base) for base in paths])
    return sum(1 for source in targets.files if source.suffix in extensions)


# [L3] Non-Blank Lines, In Thousands, Of Every File Topdown Scans With One Of The Extensions
# File set comes from Topdown's own discovery (SKIP_DIRS, generated markers, no .d.ts).
# Partly parsed files stay in: findings and kloc then share one file set.
def count_kloc(paths: Sequence[Path], extensions: tuple[str, ...]) -> float:
    targets, _ = collect_supported_files([str(base) for base in paths])
    non_blank = 0
    for source in (source for source in targets.files if source.suffix in extensions):
        text = source.read_text(encoding="utf-8", errors="replace")
        non_blank += sum(1 for line in text.splitlines() if line.strip())
    return non_blank / 1000


# [L2] Refuse To Measure Unless The Checkout Is At The Pinned SHA And Has Every Analysed Path
def verify_checkout(pin: Pin, root: Path) -> None:
    checkout = root / pin.repo_dir
    has_git = (checkout / ".git").exists()
    head = git(["rev-parse", "--verify", "-q", "HEAD"], checkout, check=False) if has_git else ""
    if head != pin.sha:
        found = head[:12] or "nothing"
        raise RuntimeError(f"{pin.name}: checkout at {found}, pin is {pin.sha[:12]}; run fetch")
    missing = [sub for sub in pin.paths if not (checkout / sub).is_dir()]
    if missing:
        raise RuntimeError(f"{pin.name}: missing {missing} under {checkout}; run fetch")


# [L3] Run git And Return Its Stripped stdout; A Failed Call Raises Unless `check` Is False
def git(args: Sequence[str], cwd: Path, *, check: bool = True) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if check and done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout.strip()


# [L3] Corpus Checkout Root: $TOPDOWN_CORPUS_DIR When Set, Else ~/Documents/GitHub/topdown-corpus
def corpus_root() -> Path:
    return Path(os.environ.get(CORPUS_ENV) or DEFAULT_CORPUS_DIR)


# [L2] Findings Per Kloc For Every Language, As Language -> Rule Key -> Rate
def language_rates(totals: Mapping[str, Measure]) -> dict[str, dict[str, float]]:
    return {
        language: per_kloc(measure.counts, measure.kloc) for language, measure in totals.items()
    }


# [L3] Findings Per Kloc For Each Rule Key: count divided by kloc
def per_kloc(counts: dict[str, int], kloc: float) -> dict[str, float]:
    if kloc <= 0:
        raise ValueError(f"kloc must be positive, got {kloc}")
    return {rule_key: count / kloc for rule_key, count in counts.items()}


# [L3] Rule Key Of A Violation Row: `RULE/category`, Or The Bare Rule Id Without A Category
def rule_key_of(row: Mapping[str, object]) -> str:
    category = row.get("category")
    return f"{row['rule']}/{category}" if category else str(row["rule"])
