"""Harness part: the argparse parser of corpus.py (every subcommand, its flags and defaults).

This module only names the subcommands; corpus.py maps each name to its handler.
"""

from __future__ import annotations

import argparse
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
SAMPLES_DIR = HARNESS_DIR / "samples"
DEFAULT_SEED = 11


# [L2] The Subcommand Parser: Every Subcommand With Its Flags; Handlers Are Looked Up By Name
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
    commands.add_parser("fetch", parents=[shared], help="shallow-fetch pinned repos")
    measure = commands.add_parser(
        "measure", parents=[shared, configured], help="findings per kloc by rule and language"
    )
    measure.add_argument("--json", dest="as_json", action="store_true", help="JSON output")
    sample = commands.add_parser(
        "sample", parents=[shared, configured], help="random findings for one rule"
    )
    sample.add_argument("--rule", required=True, help="rule key, e.g. CANON-03/arity, or all")
    sample.add_argument("--n", dest="count", type=int, default=20, help="findings to draw")
    sample.add_argument("--seed", type=int, default=DEFAULT_SEED, help="sampling seed")
    sample.add_argument("--pin", help="only this pin's findings")
    sample.add_argument("--level", help="only findings at this level, e.g. block")
    sample.add_argument("--out", type=Path, default=SAMPLES_DIR, help="directory to write to")
    commands.add_parser(
        "compare",
        parents=[shared, configured],
        help="fail when a rate leaves its drift-floor/ceiling band",
    )
    init_config = commands.add_parser(
        "init-config", parents=[shared], help="write the config topdown init --yes makes for a pin"
    )
    init_config.add_argument("--pin", required=True, help="pin name, as in pins.toml")
    init_config.add_argument("--out", required=True, type=Path, help="file to write")
    limits = commands.add_parser(
        "limits", parents=[shared], help="propose ceilings and floors from tuning rates"
    )
    limits.add_argument("--keys", help="comma-separated rule keys (default: every key in a file)")
    limits.add_argument("--write", action="store_true", help="save both limit files")
    taste = commands.add_parser(
        "taste", parents=[shared], help="order, tier-tag and call-depth rates (never gated)"
    )
    taste.add_argument("--json", dest="as_json", action="store_true", help="JSON output")
    judge = commands.add_parser(
        "judge-table", parents=[shared], help="before/after/control tables of judged samples"
    )
    judge.add_argument("--verdicts", required=True, type=Path, help="DIR/<pin>/<rule>.jsonl files")
    judge.add_argument("--before", required=True, type=Path, help="measure --json before")
    judge.add_argument("--after", required=True, type=Path, help="measure --json after")
    judge.add_argument("--control", required=True, type=Path, help="measure --json of control")
    return parser
