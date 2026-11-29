"""Pinned corpus regression harness for Topdown (scripts only; topdown/ never imports this).

Subcommands:
  fetch              shallow-fetch every pinned repo at its SHA under the corpus root
  measure [--json]   findings per kloc by rule key and language (taste rules included)
  sample --rule KEY|all [--pin NAME] [--level L] [--out DIR]
                     random findings for one rule, or one file per rule with `all`
  compare            exit 1 when a non-taste rate exceeds its ceiling (ceilings.json) or
                     drops below its drift floor (drift_floors.json)
  init-config        write the config `topdown init --yes` makes for one pinned checkout
  limits [--keys K,..] [--write]
                     propose ceilings and floors from tuning rates (always skips held-out and locked pins)

Every subcommand but `limits` skips locked pins unless --include-locked is given; limits ignores it.
measure, sample and compare take --pin-config NAME=PATH to scan a pin under that config file
(a pin with `config = "init"` needs one; write it with init-config).
Corpus repos are analysed as data: Topdown parses them, nothing from them is built or run.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from corpus_config import init_config_text, parse_pin_configs
from corpus_limits import (
    TASTE_RULES,
    _ceiling_limits,
    changed_limits,
    limit_keys,
    load_ceilings,
    load_drift_floors,
    merged_limits,
    over_ceiling,
    propose_ceiling,
    propose_floor,
    rule_languages,
    under_drift_floor,
    validate_ceilings,
    write_limits,
)
from corpus_pins import LANGUAGE_EXTENSIONS, Pin, load_all_pins, load_pins
from corpus_scan import (
    CORPUS_ENV,
    DEFAULT_CORPUS_DIR,
    NEUTRAL_CONFIG,
    PARSE_ERROR_PATH,
    TOPDOWN_ROOT,
    Measure,
    PinScan,
    TopdownRun,
    corpus_root,
    count_files,
    count_kloc,
    fetch_pin,
    git,
    language_rates,
    measured,
    per_kloc,
    read_envelope,
    rule_key_of,
    run_topdown,
    scan_all,
    scan_pin,
    split_scans,
    totals_by_language,
    verify_checkout,
)

HARNESS_DIR = Path(__file__).resolve().parent
PINS_PATH = HARNESS_DIR / "pins.toml"
CEILINGS_PATH = HARNESS_DIR / "ceilings.json"
DRIFT_FLOORS_PATH = HARNESS_DIR / "drift_floors.json"
SAMPLES_DIR = HARNESS_DIR / "samples"
DEFAULT_SEED = 11
SNIPPET_LIMIT = 200
HELD_OUT_KEY = "held_out"  # `measure --json` section holding the ungated held-out pins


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
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--include-locked",
        action="store_true",
        help="also use locked pins (controller and final judge only)",
    )
    configured = argparse.ArgumentParser(add_help=False)
    configured.add_argument(
        "--pin-config",
        dest="pin_config",
        action="append",
        default=[],
        metavar="NAME=PATH",
        help="scan pin NAME under the config file at PATH (repeatable; init pins need one)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", parents=[shared], help="shallow-fetch pinned repos")
    fetch.set_defaults(handler=cmd_fetch)
    measure = commands.add_parser(
        "measure", parents=[shared, configured], help="findings per kloc by rule and language"
    )
    measure.add_argument("--json", dest="as_json", action="store_true", help="JSON output")
    measure.set_defaults(handler=cmd_measure)
    sample = commands.add_parser(
        "sample", parents=[shared, configured], help="random findings for one rule"
    )
    sample.add_argument("--rule", required=True, help="rule key, e.g. CANON-03/arity, or all")
    sample.add_argument("--n", dest="count", type=int, default=20, help="findings to draw")
    sample.add_argument("--seed", type=int, default=DEFAULT_SEED, help="sampling seed")
    sample.add_argument("--pin", help="only this pin's findings")
    sample.add_argument("--level", help="only findings at this level, e.g. block")
    sample.add_argument("--out", type=Path, default=SAMPLES_DIR, help="directory to write to")
    sample.set_defaults(handler=cmd_sample)
    compare = commands.add_parser(
        "compare",
        parents=[shared, configured],
        help="fail when a rate leaves its drift-floor/ceiling band",
    )
    compare.set_defaults(handler=cmd_compare)
    init_config = commands.add_parser(
        "init-config", parents=[shared], help="write the config topdown init --yes makes for a pin"
    )
    init_config.add_argument("--pin", required=True, help="pin name, as in pins.toml")
    init_config.add_argument("--out", required=True, type=Path, help="file to write")
    init_config.set_defaults(handler=cmd_init_config)
    limits = commands.add_parser(
        "limits", parents=[shared], help="propose ceilings and floors from tuning rates"
    )
    limits.add_argument("--keys", help="comma-separated rule keys (default: every key in a file)")
    limits.add_argument("--write", action="store_true", help="save both limit files")
    limits.set_defaults(handler=cmd_limits)
    return parser


# [L0] `fetch`: Make Every Pinned Repo Available At Its SHA Under The Corpus Root
def cmd_fetch(arguments: argparse.Namespace) -> int:
    root = corpus_root()
    for pin in pins_for(arguments):
        print(fetch_pin(pin, root))
    return 0


# [L0] `init-config --pin NAME --out PATH`: Write The Config `topdown init --yes` Makes For A Pin
def cmd_init_config(arguments: argparse.Namespace) -> int:
    pin = next((pin for pin in pins_for(arguments) if pin.name == arguments.pin), None)
    if pin is None:
        raise RuntimeError(f"no pin named {arguments.pin!r} (locked pins need --include-locked)")
    root = corpus_root()
    verify_checkout(pin, root)
    arguments.out.write_text(init_config_text(root / pin.repo_dir), encoding="utf-8")
    print(f"wrote the init config for {pin.name} to {arguments.out}")
    return 0


# [L0] `measure [--json]`: Findings Per Kloc By Rule Key And Language (Taste Rules Included)
def cmd_measure(arguments: argparse.Namespace) -> int:
    tuning, held_out = split_scans(scan_selected(arguments, pins_for(arguments)))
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


# [L0] `sample --rule KEY|all`: Random Findings Per Rule, Narrowed By --pin, --level And --out
def cmd_sample(arguments: argparse.Namespace) -> int:
    scans = rows_for_sample(
        scan_selected(arguments, sample_pins(arguments)), arguments.pin, arguments.level
    )
    every: set[str] = set()
    for scan in scans:
        every.update(rule_key_of(row) for row in scan.rows)
    keys = sorted(every) if arguments.rule == "all" else [arguments.rule]
    for key in keys:
        picked = pick_sample(scans, key, arguments.count, arguments.seed)
        records = [sample_record(row) for row in attach_snippets(picked)]
        target = arguments.out / f"{key.replace('/', '_')}.jsonl"
        write_jsonl(target, records)
        print(f"wrote {len(records)} finding(s) to {target}")
    return 0


# [L0] `compare`: Exit 1 When A Non-Taste Rate Exceeds Its Ceiling Or Drops Below Its Drift Floor
def cmd_compare(arguments: argparse.Namespace) -> int:
    tuning, _held_out = split_scans(scan_selected(arguments, pins_for(arguments)))
    totals, rates = measured(tuning)
    breaches = over_ceiling(rates, load_ceilings(CEILINGS_PATH), TASTE_RULES)
    breaches += under_drift_floor(rates, load_drift_floors(DRIFT_FLOORS_PATH), TASTE_RULES)
    print(parse_error_summary(totals))
    for breach in breaches:
        print(breach)
    if breaches:
        print(f"{len(breaches)} rate(s) outside their drift-floor/ceiling band", file=sys.stderr)
        return 1
    print("all non-taste rates within drift floors and ceilings")
    return 0


# [L0] `limits [--keys K1,K2] [--write]`: Propose Ceilings And Floors From The Tuning Rates
def cmd_limits(arguments: argparse.Namespace) -> int:
    ceilings, floors = load_ceilings(CEILINGS_PATH), load_drift_floors(DRIFT_FLOORS_PATH)
    keys = limit_keys(arguments.keys, ceilings, floors)
    languages = rule_languages(keys)
    tuning = [pin for pin in load_all_pins(PINS_PATH) if not (pin.held_out or pin.locked)]
    _totals, rates = measured(scan_all(tuning, corpus_root()))
    new_ceilings = merged_limits(ceilings, rates, keys, languages, propose=propose_ceiling)
    new_floors = merged_limits(floors, rates, keys, languages, propose=propose_floor)
    changes = changed_limits("ceilings.json", ceilings, new_ceilings)
    changes += changed_limits("drift_floors.json", floors, new_floors)
    print("\n".join(changes) or "no limit changes")
    if arguments.write:
        write_limits(CEILINGS_PATH, new_ceilings)
        write_limits(DRIFT_FLOORS_PATH, new_floors)
    return 0


# [L1] Scan The Given Pins, Each Under Its `--pin-config` File When Given
def scan_selected(arguments: argparse.Namespace, pins: Sequence[Pin]) -> list[PinScan]:
    configs = parse_pin_configs(arguments.pin_config)
    return scan_all(pins, corpus_root(), pin_configs=configs)


# [L1] The Pins `sample` Scans: All Of Them, Or Only `--pin NAME`; An Unloaded Name Is Refused
def sample_pins(arguments: argparse.Namespace) -> list[Pin]:
    pins = pins_for(arguments)
    if arguments.pin is None:
        return pins
    chosen = [pin for pin in pins if pin.name == arguments.pin]
    if not chosen:
        raise RuntimeError(f"no pin named {arguments.pin} (locked pins need --include-locked)")
    return chosen


# [L2] The Pins A Subcommand Works On: Locked Pins Are Dropped (Named On stderr) Unless Asked For
def pins_for(arguments: argparse.Namespace) -> list[Pin]:
    pins = load_all_pins(PINS_PATH)
    if arguments.include_locked:
        return pins
    locked = [pin.name for pin in pins if pin.locked]
    if locked:
        print(
            f"skipped {len(locked)} locked pin(s): {', '.join(locked)}; "
            "locked pins are for the controller and the final judge only (--include-locked)",
            file=sys.stderr,
        )
    return [pin for pin in pins if not pin.locked]


# [L2] Keep The Scans Of `--pin` (When Given), With Each Scan's Rows Narrowed To `--level`
def rows_for_sample(scans: Sequence[PinScan], pin: str | None, level: str | None) -> list[PinScan]:
    kept: list[PinScan] = []
    for scan in scans:
        if pin is not None and scan.pin_name != pin:
            continue
        rows = [row for row in scan.rows if level is None or row["level"] == level]
        kept.append(scan._replace(rows=rows))
    return kept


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


# [L2] Add The Stripped Source Line Of Each Picked Finding (Length-Capped)
def attach_snippets(rows: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    return [
        {**row, "snippet": read_snippet(Path(str(row["file"])), int(str(row["line"])))}
        for row in rows
    ]


# [L2] One samples/<rule>.jsonl Record; `verdict` Is Filled In By Hand Afterwards
def sample_record(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "pin": row["pin"],
        "path": row["path"],
        "line": row["line"],
        "rule": rule_key_of(row),
        "level": row["level"],
        "message": row["message"],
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
