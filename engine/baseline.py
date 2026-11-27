"""Line-shift-resilient baseline ratchet for preexisting Topdown violations."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from engine.boundaries import BoundaryConfig
from engine.models import Violation

BASELINE_VERSION = 1

BaselineKey = tuple[str, str, str, str]
BaselineCounts = dict[BaselineKey, int]


class BaselineFilterResult(NamedTuple):
    """Violations remaining after baseline suppression and total suppressed count."""

    remaining: list[Violation]
    suppressed_count: int


class BaselineEntry(NamedTuple):
    """Validated baseline entry key and occurrence count."""

    key: BaselineKey
    count: int


# [L0] Write Baseline File
def write_baseline_file(baseline_path: Path, violations: list[Violation], baseline_root: Path) -> int:
    """Serialize current violations to a versioned JSON baseline file and return entry count."""
    payload = build_baseline_payload(violations, baseline_root)
    entries = payload["entries"]
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return len(entries) if isinstance(entries, list) else 0


# [L0] Load Baseline Counts
def load_baseline_counts(baseline_path: Path) -> tuple[BaselineCounts | None, str | None]:
    """Read and validate a baseline JSON file into multiset violation counts."""
    if not baseline_path.is_file():
        return None, f"Baseline file not found: {baseline_path}"
    try:
        raw_text = baseline_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"Unable to read baseline file {baseline_path}: {exc}"
    try:
        raw_payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return None, f"Malformed baseline JSON in {baseline_path}: {exc}"
    return parse_baseline_counts(raw_payload, baseline_path)


# [L1] Build Baseline Payload
def build_baseline_payload(violations: list[Violation], baseline_root: Path) -> dict[str, object]:
    """Aggregate violations into deterministic schema-v1 baseline payload."""
    counts: BaselineCounts = {}
    for violation in violations:
        key: BaselineKey = (
            normalize_baseline_path(violation.path, baseline_root),
            violation.rule,
            violation.category or "",
            violation.message,
        )
        counts[key] = counts.get(key, 0) + 1
    entries = [
        {
            "path": key[0],
            "rule": key[1],
            "category": key[2],
            "message": key[3],
            "count": counts[key],
        }
        for key in sorted(counts)
    ]
    return {
        "version": BASELINE_VERSION,
        "generated_by": "topdown",
        "entries": entries,
    }


# [L1] Filter Violations With Baseline
def filter_with_baseline(
    violations: list[Violation],
    baseline_counts: BaselineCounts,
    baseline_root: Path,
) -> BaselineFilterResult:
    """Suppress up to the recorded baseline count per (path, rule, category, message) multiset."""
    remaining_budget = dict(baseline_counts)
    remaining: list[Violation] = []
    suppressed_count = 0
    for violation in violations:
        key: BaselineKey = (
            normalize_baseline_path(violation.path, baseline_root),
            violation.rule,
            violation.category or "",
            violation.message,
        )
        available = remaining_budget.get(key, 0)
        if available > 0:
            remaining_budget[key] = available - 1
            suppressed_count += 1
        else:
            remaining.append(violation)
    return BaselineFilterResult(remaining=remaining, suppressed_count=suppressed_count)


# [L1] Parse Baseline Counts Payload
def parse_baseline_counts(raw_payload: object, baseline_path: Path) -> tuple[BaselineCounts | None, str | None]:
    """Validate decoded baseline JSON payload and return multiset counts."""
    if not isinstance(raw_payload, dict):
        return None, f"Invalid baseline {baseline_path}: expected a JSON object."
    version = raw_payload.get("version")
    if isinstance(version, bool) or version != BASELINE_VERSION:
        return None, f"Unsupported baseline version in {baseline_path}: expected {BASELINE_VERSION}."
    raw_entries = raw_payload.get("entries")
    if not isinstance(raw_entries, list):
        return None, f"Invalid baseline {baseline_path}: 'entries' must be a list."
    counts: BaselineCounts = {}
    for entry in raw_entries:
        parsed_entry, entry_error = parse_baseline_entry(entry, baseline_path)
        if entry_error is not None or parsed_entry is None:
            return None, entry_error
        counts[parsed_entry.key] = counts.get(parsed_entry.key, 0) + parsed_entry.count
    return counts, None


# [L3] Resolve Baseline Root Directory
def resolve_baseline_root(first_target: Path, boundary_cfg: object) -> Path:
    """Return the root directory used to normalize baseline file paths."""
    if isinstance(boundary_cfg, BoundaryConfig):
        return boundary_cfg.root_dir
    return first_target if first_target.is_dir() else first_target.parent


# [L3] Normalize Path To Baseline Root
def normalize_baseline_path(raw_path: str, baseline_root: Path) -> str:
    """Normalize a violation path to a forward-slash path relative to baseline_root when inside it."""
    raw_posix = raw_path.replace("\\", "/")
    candidate = Path(raw_posix)
    try:
        resolved_root = baseline_root.resolve()
        if candidate.is_absolute() or candidate.exists():
            target = candidate.resolve()
        else:
            target = (resolved_root / candidate).resolve()
        return target.relative_to(resolved_root).as_posix()
    except (OSError, ValueError):
        return PurePosixPath(raw_posix).as_posix()


# [L3] Parse Single Baseline Entry
def parse_baseline_entry(entry: object, baseline_path: Path) -> tuple[BaselineEntry | None, str | None]:
    """Validate a single baseline entry dictionary and normalize its path separator."""
    if not isinstance(entry, dict):
        return None, f"Invalid baseline entry in {baseline_path}: expected an object."
    raw_path = entry.get("path")
    rule = entry.get("rule")
    category = entry.get("category")
    message = entry.get("message")
    count = entry.get("count")
    if not (
        isinstance(raw_path, str)
        and isinstance(rule, str)
        and isinstance(category, str)
        and isinstance(message, str)
    ):
        return None, f"Invalid baseline entry in {baseline_path}: path, rule, category, and message must be strings."
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        return None, f"Invalid baseline entry in {baseline_path}: count must be a positive integer."
    key: BaselineKey = (raw_path.replace("\\", "/"), rule, category, message)
    return BaselineEntry(key=key, count=count), None
