"""`topdown check` option record, mode-conflict validation, and baseline file I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from topdown.core.models import Violation
from topdown.core.report.baseline import (
    BaselineCounts,
    build_baseline_payload,
    count_violations,
    grown_keys,
    growth_message,
    parse_baseline_counts,
)

EXIT_OK, EXIT_VIOLATIONS, EXIT_ERROR = 0, 1, 2
MODE_CONFLICT = (
    "Choose only one of --outline, --xray, --receipt, --refactor-plan, --write-baseline."
)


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
    modes = (options.outline, options.xray, options.receipt, options.refactor_plan)
    if sum(modes) + int(options.write_baseline is not None) > 1:
        return MODE_CONFLICT
    for conflicts, message in _flag_conflicts(options):
        if conflicts:
            return message
    return None


# [L3] (Conflict Detected, Usage Message) Pairs For The Pairwise Flag Rules
def _flag_conflicts(options: CheckOptions) -> tuple[tuple[bool, str], ...]:
    has_baseline = options.baseline_path is not None
    return (
        (
            options.receipt and options.as_json,
            "--receipt emits Markdown and cannot be combined with --json.",
        ),
        (
            options.write_baseline is not None and has_baseline,
            "--write-baseline cannot be combined with --baseline.",
        ),
        (
            options.write_baseline is not None and options.changed_ref is not None,
            "--changed cannot be combined with --write-baseline: "
            "a baseline must record every finding, not only the new ones.",
        ),
        (
            has_baseline and (options.outline or options.xray),
            "--baseline cannot be combined with --outline or --xray.",
        ),
        (
            options.accept_new and options.write_baseline is None,
            "--accept-new requires --write-baseline.",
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
    grown = grown_keys(recorded, count_violations(violations))
    return growth_message(grown) if grown else None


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
