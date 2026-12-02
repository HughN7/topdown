"""`topdown check` option record, mode-conflict validation, and baseline file I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from topdown.core.models import Violation
from topdown.core.report.baseline import (
    BaselineCounts,
    build_baseline_payload,
    grown_keys_for,
    growth_message,
    parse_baseline_counts,
    stale_entries,
)

EXIT_OK, EXIT_VIOLATIONS, EXIT_ERROR = 0, 1, 2
CHANGED_WITH_WRITE_BASELINE = (
    "--changed cannot be combined with --write-baseline: "
    "a baseline must record every finding, not only the new ones."
)
ACCEPT_NEW_NEEDS_WRITE = "--accept-new requires --write-baseline."


@dataclass(frozen=True)
class CheckOptions:
    """Parsed `topdown check` flags (mode flags are mutually exclusive)."""

    paths: tuple[str, ...]
    as_json: bool = False
    config_path: Path | None = None
    changed_ref: str | None = None
    outline: bool = False
    xray: bool = False
    receipt: bool = False
    refactor_plan: bool = False
    churn: bool = False
    baseline_path: Path | None = None
    write_baseline: Path | None = None
    accept_new: bool = False
    strict: bool = False


# [L0] Usage Error For An Invalid Flag Combination (None When The Options Are Valid)
def validate_options(options: CheckOptions) -> str | None:
    mode_err = check_mode_error(options)
    if mode_err is not None:
        return mode_err
    for conflicts, message in _flag_conflicts(options):
        if conflicts:
            return message
    return None


# [L0] Usage Error Naming The Mode Flags Given Together (None When At Most One Mode Is Given)
def check_mode_error(options: CheckOptions) -> str | None:
    given = _mode_flags_given(options)
    if len(given) <= 1:
        return None
    return f"Choose one mode per run; got {_join_flags(given)}."


# [L3] The Mode Flags That Are Set, In Usage Order
def _mode_flags_given(options: CheckOptions) -> list[str]:
    flags = (
        ("--outline", options.outline),
        ("--xray", options.xray),
        ("--receipt", options.receipt),
        ("--refactor-plan", options.refactor_plan),
        ("--write-baseline", options.write_baseline is not None),
    )
    return [flag for flag, is_set in flags if is_set]


# [L3] "--a and --b" For Two Flags, "--a, --b, and --c" For More
def _join_flags(flags: list[str]) -> str:
    if len(flags) == 2:
        return f"{flags[0]} and {flags[1]}"
    return ", ".join(flags[:-1]) + f", and {flags[-1]}"


# [L3] (Conflict Detected, Usage Message) Pairs For The Pairwise Flag Rules
def _flag_conflicts(options: CheckOptions) -> tuple[tuple[bool, str], ...]:
    has_baseline = options.baseline_path is not None
    return (
        (
            options.write_baseline is not None and has_baseline,
            "--write-baseline cannot be combined with --baseline.",
        ),
        (
            options.write_baseline is not None and options.changed_ref is not None,
            CHANGED_WITH_WRITE_BASELINE,
        ),
        (
            has_baseline and (options.outline or options.xray),
            "--baseline cannot be combined with --outline or --xray.",
        ),
        (
            options.accept_new and options.write_baseline is None,
            ACCEPT_NEW_NEEDS_WRITE,
        ),
        (options.churn and not options.refactor_plan, "--churn requires --refactor-plan."),
    )


# [L1] Serialize Violations To A Versioned Baseline File; Returns The Entry Count Or An Error
def write_baseline_file(
    baseline_path: Path, violations: tuple[Violation, ...], *, accept_new: bool = False
) -> tuple[int, str | None]:
    refusal = None if accept_new else _growth_refusal(baseline_path, violations)
    if refusal is not None:
        return 0, refusal
    payload = build_baseline_payload(violations)
    entries = payload["entries"]
    count = len(entries) if isinstance(entries, list) else 0
    try:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        return 0, f"Unable to write baseline file {baseline_path}: {exc}"
    return count, None


# [L2] Refusal For A Rewrite That Adds Entries Over An Existing Baseline (None When Allowed)
def _growth_refusal(baseline_path: Path, violations: tuple[Violation, ...]) -> str | None:
    if not baseline_path.is_file():
        return None
    recorded, error = load_baseline(baseline_path)
    if recorded is None:
        return (
            f"{error or f'Invalid baseline file: {baseline_path}'} Pass --accept-new to rewrite it."
        )
    grown = grown_keys_for(recorded, violations)
    return growth_message(grown, stale_entries(recorded, violations)) if grown else None


# [L3] Read And Validate A Baseline File Into Multiset Counts
def load_baseline(baseline_path: Path) -> tuple[BaselineCounts | None, str | None]:
    if not baseline_path.is_file():
        return None, f"Baseline file not found: {baseline_path}"
    try:
        raw_payload = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"Unable to read baseline file {baseline_path}: {exc}"
    except json.JSONDecodeError as exc:
        return None, f"Malformed baseline JSON in {baseline_path}: {exc}"
    return parse_baseline_counts(raw_payload, str(baseline_path))
