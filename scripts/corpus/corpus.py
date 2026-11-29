"""Pinned corpus regression harness for Topdown (scripts only; topdown/ never imports this).

Subcommands:
  fetch              shallow-fetch every pinned repo at its SHA under the corpus root
  measure [--json]   findings per kloc by rule key and language (taste rules included)
  sample --rule KEY  random findings for one rule, written to samples/<rule>.jsonl
  compare            exit 1 when a non-taste rate exceeds its ceiling (ceilings.json) or
                     drops below its recall floor (floors.json)

Corpus repos are analysed as data: Topdown parses them, nothing from them is built or run.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from topdown.shell.discovery import collect_supported_files

HARNESS_DIR = Path(__file__).resolve().parent
TOPDOWN_ROOT = HARNESS_DIR.parents[1]
PINS_PATH = HARNESS_DIR / "pins.toml"
CEILINGS_PATH = HARNESS_DIR / "ceilings.json"
FLOORS_PATH = HARNESS_DIR / "floors.json"
SAMPLES_DIR = HARNESS_DIR / "samples"
CORPUS_ENV = "TOPDOWN_CORPUS_DIR"
DEFAULT_CORPUS_DIR = Path.home() / "Documents" / "GitHub" / "topdown-corpus"
TASTE_RULES = frozenset(
    {
        "CANON-01/order",
        "CANON-01/fn-lines",
        "CANON-01/type-lines",
        "CANON-01/fn-target",
        "CANON-01/type-target",
        "CANON-01/file-target",
    }
)
LANGUAGE_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "rust": (".rs",),
    "swift": (".swift",),
    "zig": (".zig",),
    "c": (".c", ".h"),
    "typescript": (".ts",),
    "python": (".py",),
    "go": (".go",),
}
NEUTRAL_CONFIG = "require_tier_tags = false\n"
DEFAULT_SEED = 11
SNIPPET_LIMIT = 200
HELD_OUT_KEY = "held_out"  # `measure --json` section holding the ungated held-out pins
# Topdown's parse-error text starts with `path:line: ...` or `path: ...`; the path is the group.
PARSE_ERROR_PATH = re.compile(r"^(?P<path>.+?)(?::\d+)?: ")


@dataclass(frozen=True)
class Pin:
    name: str
    url: str
    sha: str
    paths: tuple[str, ...]
    language: str
    held_out: bool = False

    # [L3] Checkout Directory Name Taken From The Repository URL (zed, ghostty, linux...)
    @property
    def repo_dir(self) -> str:
        return self.url.rstrip("/").rsplit("/", 1)[-1]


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


# [L0] Entry Point: Run The Chosen Subcommand; Usage, Corpus And Topdown Errors Exit 2
def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        return arguments.handler(arguments)
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        print(f"corpus: {error}", file=sys.stderr)
        return 2


# [L2] Subcommand Parser; Each Subcommand Stores Its Handler In `handler`
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="corpus", description="Topdown corpus harness.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="shallow-fetch pinned repos").set_defaults(handler=cmd_fetch)
    measure = commands.add_parser("measure", help="findings per kloc by rule and language")
    measure.add_argument("--json", dest="as_json", action="store_true", help="JSON output")
    measure.set_defaults(handler=cmd_measure)
    sample = commands.add_parser("sample", help="random findings for one rule")
    sample.add_argument("--rule", required=True, help="rule key, e.g. CANON-03/arity")
    sample.add_argument("--n", dest="count", type=int, default=20, help="findings to draw")
    sample.add_argument("--seed", type=int, default=DEFAULT_SEED, help="sampling seed")
    sample.set_defaults(handler=cmd_sample)
    compare = commands.add_parser(
        "compare", help="fail when a rate leaves its floor-to-ceiling band"
    )
    compare.set_defaults(handler=cmd_compare)
    return parser


# [L1] `fetch`: Make Every Pinned Repo Available At Its SHA Under The Corpus Root
def cmd_fetch(arguments: argparse.Namespace) -> int:
    root = corpus_root()
    for pin in load_pins(PINS_PATH):
        print(fetch_pin(pin, root))
    return 0


# [L0] `measure [--json]`: Findings Per Kloc By Rule Key And Language (Taste Rules Included)
def cmd_measure(arguments: argparse.Namespace) -> int:
    tuning, held_out = split_scans(scan_all(load_pins(PINS_PATH), corpus_root()))
    main_part, held_part = measured(tuning), measured(held_out)
    if arguments.as_json:
        payload = report_payload(*main_part)
        payload[HELD_OUT_KEY] = report_payload(*held_part)
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    print(format_table(*main_part))
    if held_part[0]:
        print()
        print(f"{HELD_OUT_KEY} (measured only, never gated):")
        print(format_table(*held_part))
    return 0


# [L0] `sample --rule KEY --n N`: Random Findings For One Rule, Written To samples/<rule>.jsonl
def cmd_sample(arguments: argparse.Namespace) -> int:
    scans = scan_all(load_pins(PINS_PATH), corpus_root())
    picked = pick_sample(scans, arguments.rule, arguments.count, arguments.seed)
    records = [sample_record(row) for row in attach_snippets(picked)]
    target = SAMPLES_DIR / f"{arguments.rule.replace('/', '_')}.jsonl"
    write_jsonl(target, records)
    print(f"wrote {len(records)} finding(s) to {target}")
    return 0


# [L0] `compare`: Exit 1 When A Non-Taste Rate Exceeds Its Ceiling Or Drops Below Its Floor
def cmd_compare(arguments: argparse.Namespace) -> int:
    tuning, _held_out = split_scans(scan_all(load_pins(PINS_PATH), corpus_root()))
    totals, rates = measured(tuning)
    breaches = over_ceiling(rates, load_ceilings(CEILINGS_PATH), TASTE_RULES)
    breaches += under_floor(rates, load_floors(FLOORS_PATH), TASTE_RULES)
    print(parse_error_summary(totals))
    for breach in breaches:
        print(breach)
    if breaches:
        print(f"{len(breaches)} rate(s) outside their floor/ceiling band", file=sys.stderr)
        return 1
    print("all non-taste rates within floors and ceilings")
    return 0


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


# [L1] Verify Every Pin's Checkout, Then Scan Each Pin In Turn
def scan_all(pins: Sequence[Pin], root: Path) -> list[PinScan]:
    scans: list[PinScan] = []
    for pin in pins:
        verify_checkout(pin, root)
        scans.append(scan_pin(pin, root))
    return scans


# [L2] Topdown Findings (Repo-Relative Path, Pin Name) Plus Non-Blank Kloc For One Pin
def scan_pin(pin: Pin, root: Path) -> PinScan:
    checkout = (root / pin.repo_dir).resolve()
    paths = [checkout / sub for sub in pin.paths]
    extensions = LANGUAGE_EXTENSIONS[pin.language]
    with tempfile.TemporaryDirectory() as scratch:
        # Topdown reports paths relative to the config's directory, so resolve them in there.
        config_dir = Path(scratch)
        run = read_envelope(run_topdown(paths, config_dir), config_dir)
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


# [L2] Add The Stripped Source Line Of Each Picked Finding (Length-Capped)
def attach_snippets(rows: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    return [
        {**row, "snippet": read_snippet(Path(str(row["file"])), int(str(row["line"])))}
        for row in rows
    ]


# [L2] Rules Whose Measured Rate Exceeds Their Ceiling; Taste Rules And Unlisted Rules Never Count
def over_ceiling(
    measured: dict[str, dict[str, float]],
    ceilings: dict[str, dict[str, float]],
    taste: frozenset[str],
) -> list[str]:
    breaches: list[str] = []
    for language, rates in sorted(measured.items()):
        breaches.extend(
            f"{language} {rule_key}: {rates[rule_key]:.2f} > ceiling {ceiling:.2f}"
            for rule_key, ceiling in sorted(ceilings.get(language, {}).items())
            if rule_key not in taste and rule_key in rates and rates[rule_key] > ceiling
        )
    return breaches


# [L2] Rules Whose Measured Rate Fell Below Their Recall Floor; A Rule Absent From Measure Is 0
def under_floor(
    measured: dict[str, dict[str, float]],
    floors: dict[str, dict[str, float]],
    taste: frozenset[str],
) -> list[str]:
    breaches: list[str] = []
    # A floor for a language not measured in this run (pin removed) has nothing to check
    for language, rates in sorted(measured.items()):
        breaches.extend(
            f"{language} {rule_key}: {rates.get(rule_key, 0.0):.2f} < floor {floor:.2f}"
            for rule_key, floor in sorted(floors.get(language, {}).items())
            if rule_key not in taste and rates.get(rule_key, 0.0) < floor
        )
    return breaches


# [L2] Up To `count` Findings For One Rule Across All Pins, Chosen Reproducibly By Seed
def pick_sample(
    scans: Sequence[PinScan], rule_key: str, count: int, seed: int
) -> list[dict[str, object]]:
    candidates: list[dict[str, object]] = []
    for scan in scans:
        candidates.extend(row for row in scan.rows if rule_key_of(row) == rule_key)
    if len(candidates) <= count:
        return candidates
    return random.Random(seed).sample(candidates, count)


# [L2] One samples/<rule>.jsonl Record; `verdict` Is Filled In By Hand Afterwards
def sample_record(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "pin": row["pin"],
        "path": row["path"],
        "line": row["line"],
        "rule": rule_key_of(row),
        "snippet": row["snippet"],
        "verdict": "",
    }


# [L3] The Stripped Text Of One 1-Based Line (Empty When Out Of Range)
def read_snippet(source: Path, line_number: int) -> str:
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    if 1 <= line_number <= len(lines):
        return lines[line_number - 1].strip()[:SNIPPET_LIMIT]
    return ""


# [L3] Write Records As JSON Lines, Creating The Parent Directory And Replacing The File
def write_jsonl(target: Path, records: Iterable[Mapping[str, object]]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    target.write_text(text, encoding="utf-8")


# [L3] Run Topdown's JSON Check On Paths With A Neutral Config In config_dir; Return Its stdout
def run_topdown(paths: Sequence[Path], config_dir: Path) -> str:
    (config_dir / "topdown.toml").write_text(NEUTRAL_CONFIG, encoding="utf-8")
    command = [
        sys.executable,
        "-m",
        "topdown",
        "check",
        "--json",
        "--config",
        str(config_dir / "topdown.toml"),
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


# [L3] Parse pins.toml Into Pins And Reject A Language Without Adapter Extensions
def load_pins(path: Path) -> list[Pin]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    pins = [
        Pin(
            row["name"],
            row["url"],
            row["sha"],
            tuple(row["paths"]),
            row["language"],
            row.get("held_out", False) is True,
        )
        for row in raw["repo"]
    ]
    unknown = sorted({pin.language for pin in pins} - set(LANGUAGE_EXTENSIONS))
    if unknown:
        raise ValueError(f"pins.toml: no adapter extensions for {unknown}")
    return pins


# [L1] Per-Language Ceilings From ceilings.json; A Missing Entry Means The Rule Is Not Gated
def load_ceilings(path: Path) -> dict[str, dict[str, float]]:
    return validate_ceilings(json.loads(path.read_text(encoding="utf-8")))


# [L1] Per-Language Recall Floors From floors.json; A Missing Entry Means No Floor
def load_floors(path: Path) -> dict[str, dict[str, float]]:
    return validate_ceilings(json.loads(path.read_text(encoding="utf-8")), "floors.json")


# [L2] Check A Rate File Is {language: {rule_key: number}}; Anything Else Is A ValueError (Exit 2)
def validate_ceilings(raw: object, name: str = "ceilings.json") -> dict[str, dict[str, float]]:
    if not isinstance(raw, dict):
        raise ValueError(f"{name} must be an object of {{language: {{rule_key: number}}}}")
    return {language: _ceiling_limits(language, limits, name) for language, limits in raw.items()}


# [L3] One Language's Rule Keys Mapped To Floats; A Non-Dict Or Non-Number Is A ValueError
def _ceiling_limits(language: str, limits: object, name: str) -> dict[str, float]:
    if not isinstance(limits, dict):
        raise ValueError(f"{name}: {language!r} must map rule keys to numbers")
    for rule_key, ceiling in limits.items():
        if isinstance(ceiling, bool) or not isinstance(ceiling, int | float):
            raise ValueError(f"{name}: {language}/{rule_key} must be a number")
    return {key: float(value) for key, value in limits.items()}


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


# [L3] JSON Payload For `measure --json`: Kloc, Raw Counts And Rates Per Language
def report_payload(totals: Mapping[str, Measure], rates: Mapping[str, object]) -> dict[str, object]:
    return {
        language: {
            "kloc": round(totals[language].kloc, 3),
            "parse_error_files": totals[language].unparsed,
            "findings": dict(totals[language].counts),
            "per_kloc": rates[language],
        }
        for language in sorted(totals)
    }


# [L2] One Line Counting Partly Parsed Files Across Languages; Their Lines Stay In kloc
def parse_error_summary(totals: Mapping[str, Measure]) -> str:
    unparsed = sum(measure.unparsed for measure in totals.values())
    return f"parse-error files (partly parsed, counted in kloc and findings): {unparsed}"


# [L3] Human-Readable `measure` Table: A Header Per Language, Then One Row Per Rule
def format_table(totals: Mapping[str, Measure], rates: Mapping[str, dict[str, float]]) -> str:
    lines: list[str] = []
    for language in sorted(totals):
        measure = totals[language]
        lines.append(f"{language}: {measure.kloc:.1f} kloc, {measure.unparsed} parse-error file(s)")
        for rule_key in sorted(rates[language]):
            count = totals[language].counts[rule_key]
            rate = rates[language][rule_key]
            lines.append(f"  {rule_key:<34} {count:>7}  {rate:>8.2f} per kloc")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
