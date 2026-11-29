"""Scan coverage statistics and their one-line summary formatting (pure)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from topdown.core.specs import NOT_STATICALLY_PROVEN


@dataclass(frozen=True)
class CoverageStats:
    files_checked: int
    files_partial: int
    partial_scopes: tuple[str, ...]
    files_excluded: int
    files_unsupported: int
    unsupported_extensions: tuple[str, ...]
    not_proven: tuple[str, ...] = NOT_STATICALLY_PROVEN


class FindingCounts(NamedTuple):
    blocking: int
    advisory: int


# [L1] One-Line Coverage Summary For Stderr
def format_coverage_summary(
    coverage: CoverageStats,
    *,
    violation_count: int | None = None,
    changed_filter: str | None = None,
    baseline_suppressed: int | None = None,
    counts: FindingCounts | None = None,
) -> str:
    details = format_coverage_details(coverage)
    scope_note = f" (changed filter: {changed_filter})" if changed_filter is not None else ""
    if counts is not None:
        findings = f"{counts.blocking} blocking, {counts.advisory} advisory"
    elif violation_count is not None:
        findings = f"{violation_count} violations"
    else:
        return f"topdown [tree-sitter]: {details}{scope_note}"
    baseline_note = (
        f", {baseline_suppressed} baseline-suppressed" if baseline_suppressed is not None else ""
    )
    return (
        f"topdown [tree-sitter]: {details}, {findings}"
        f"{baseline_note}{scope_note}; structural-only (behavioral/async paths unverified)"
    )


# [L3] Format Coverage Counts And Partial/Unsupported Notes
def format_coverage_details(coverage: CoverageStats) -> str:
    if coverage.files_partial > 0 and coverage.partial_scopes:
        partial_part = f" ({coverage.files_partial} partial: {'; '.join(coverage.partial_scopes)})"
    elif coverage.files_partial > 0:
        partial_part = f" ({coverage.files_partial} partial)"
    else:
        partial_part = ""
    ext_part = (
        f" ({', '.join(coverage.unsupported_extensions)})"
        if coverage.files_unsupported > 0 and coverage.unsupported_extensions
        else ""
    )
    return (
        f"{coverage.files_checked} checked{partial_part}, "
        f"{coverage.files_excluded} excluded, "
        f"{coverage.files_unsupported} unsupported{ext_part}"
    )
