"""Scan coverage statistics and their one-line summary formatting (pure)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from topdown.core.specs import NOT_STATICALLY_PROVEN

SUMMARY_PREFIX = "topdown [tree-sitter]: "
SCOPE_NOTE = " (changed filter: {changed_filter})"
FINDINGS_COUNTS = "{blocking} blocking, {advisory} advisory"
FINDINGS_VIOLATIONS = "{count} violations"
BASELINE_NOTE = ", {count} baseline-suppressed"
STRUCTURAL_ONLY = "; structural-only (behavioral/async paths unverified)"
COVERAGE_DETAILS = "{checked} checked{partial}, {excluded} excluded, {unsupported} unsupported{ext}"
UNCHECKED_NOTE = ", {count} imports not checked"
PARTIAL_SCOPES_NOTE = " ({count} partial: {scopes})"
PARTIAL_NOTE = " ({count} partial)"
EXTENSIONS_NOTE = " ({extensions})"


@dataclass(frozen=True)
class CoverageStats:
    files_checked: int
    files_partial: int
    partial_scopes: tuple[str, ...]
    files_excluded: int
    files_unsupported: int
    unsupported_extensions: tuple[str, ...]
    not_proven: tuple[str, ...] = NOT_STATICALLY_PROVEN
    imports_unchecked: int = 0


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
    scope_note = (
        SCOPE_NOTE.format(changed_filter=changed_filter) if changed_filter is not None else ""
    )
    if counts is not None:
        findings = FINDINGS_COUNTS.format(blocking=counts.blocking, advisory=counts.advisory)
    elif violation_count is not None:
        findings = FINDINGS_VIOLATIONS.format(count=violation_count)
    else:
        return f"{SUMMARY_PREFIX}{details}{scope_note}"
    baseline_note = (
        BASELINE_NOTE.format(count=baseline_suppressed) if baseline_suppressed is not None else ""
    )
    return f"{SUMMARY_PREFIX}{details}, {findings}{baseline_note}{scope_note}{STRUCTURAL_ONLY}"


# [L3] Format Coverage Counts And Partial/Unsupported Notes
def format_coverage_details(coverage: CoverageStats) -> str:
    if coverage.files_partial > 0 and coverage.partial_scopes:
        scopes = "; ".join(coverage.partial_scopes)
        partial_part = PARTIAL_SCOPES_NOTE.format(count=coverage.files_partial, scopes=scopes)
    elif coverage.files_partial > 0:
        partial_part = PARTIAL_NOTE.format(count=coverage.files_partial)
    else:
        partial_part = ""
    ext_part = (
        EXTENSIONS_NOTE.format(extensions=", ".join(coverage.unsupported_extensions))
        if coverage.files_unsupported > 0 and coverage.unsupported_extensions
        else ""
    )
    details = COVERAGE_DETAILS.format(
        checked=coverage.files_checked,
        partial=partial_part,
        excluded=coverage.files_excluded,
        unsupported=coverage.files_unsupported,
        ext=ext_part,
    )
    if coverage.imports_unchecked > 0:
        return details + UNCHECKED_NOTE.format(count=coverage.imports_unchecked)
    return details
