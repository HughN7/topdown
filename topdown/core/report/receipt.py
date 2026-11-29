"""`--receipt` verification receipt rendering over pre-evaluated results (pure)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from topdown.core.models import CcHotspot, ParsedFile, Violation, format_rule_label
from topdown.core.report.balance import (
    CAP_NEAR_LINES,
    CAP_NOTE_COUNT,
    CAP_NOTE_SHARE,
    F_CEILING,
    Balance,
)
from topdown.core.report.coverage import CoverageStats, format_coverage_details
from topdown.core.report.surface import FileSurface, classify_verification_surface
from topdown.core.rule_levels import has_blocking


@dataclass(frozen=True)
class ReceiptStats:
    files_checked: int
    waivers: int
    boundaries_enabled: bool
    pure_dirs_count: int
    coverage: CoverageStats
    changed_filter: str | None = None
    surfaces: tuple[FileSurface, ...] = ()
    cc_hotspots: tuple[CcHotspot, ...] = ()
    baseline_suppressed: int | None = None
    parse_errors: tuple[str, ...] = ()
    balance: Balance | None = None


# [L0] Count Waivers From AST-Extracted Ignore Directives
def count_waivers(parsed_files: Sequence[ParsedFile]) -> int:
    return sum(len(block.directives) for parsed in parsed_files for block in parsed.blocks)


# [L0] Render The Markdown Verification Receipt
def format_verification_receipt(stats: ReceiptStats, violations: Sequence[Violation]) -> str:
    boundary_status, boundary_detail = _boundary_row(stats, violations)
    scope_suffix = (
        f" (changed filter: {stats.changed_filter})" if stats.changed_filter is not None else ""
    )
    surface_status, surface_detail = classify_verification_surface(stats.surfaces)
    raw_not_proven = ", ".join(stats.coverage.not_proven)
    not_proven = f"{raw_not_proven[0].upper()}{raw_not_proven[1:]}" if raw_not_proven else "None"
    lines = [
        "## Topdown Verification Receipt",
        "",
        "| Check | Status | Details |",
        "|---|---|---|",
        f"| **Structural Compliance** | {_structural_status(stats, violations)} | "
        f"{stats.files_checked} files checked{scope_suffix}, {_level_counts(violations)}"
        f"{_parse_note(stats)} |",
        f"| **Coverage & Scope** | tree-sitter | {format_coverage_details(stats.coverage)} |",
        f"| **Override Waivers (`CANON-08`)** | {stats.waivers} waivers | "
        "Explicit `topdown-ignore` annotations across checked files |",
        f"| **Boundary Integrity (`CANON-02`)** | {boundary_status} | {boundary_detail} |",
        f"| **Verification Surface** | {surface_status} | {surface_detail} |",
    ]
    hotspot_row = _hotspot_row(stats.cc_hotspots)
    if hotspot_row is not None:
        lines.append(hotspot_row)
    if stats.baseline_suppressed is not None:
        lines.append(
            f"| **Baseline Ratchet** | Active | "
            f"{stats.baseline_suppressed} preexisting suppressed, {len(violations)} new |"
        )
    lines.append(f"| **Not Statically Verified** | Advisory | {not_proven} |")
    balance_row = _balance_row(stats.balance)
    if balance_row is not None:
        lines.append(balance_row)
    if stats.parse_errors:
        lines.extend(["", "### Parse Errors", ""])
        lines.extend(f"- {message}" for message in stats.parse_errors)
    if violations:
        lines.extend(["", "### Violations", ""])
        lines.extend(
            f"- {entry.level} {entry.path}:{entry.line}: "
            f"{format_rule_label(entry.rule, entry.category)} {entry.message}"
            for entry in violations
        )
    return "\n".join(lines)


# [L1] Block And Warn Counts For The Structural Compliance Detail
def _level_counts(violations: Sequence[Violation]) -> str:
    blocks = sum(1 for entry in violations if entry.level == "block")
    return f"{blocks} block / {len(violations) - blocks} warn"


# [L1] FAIL On A block Finding, PARTIAL When Any File Failed To Parse, Else PASS
def _structural_status(stats: ReceiptStats, violations: Sequence[Violation]) -> str:
    if has_blocking(violations):
        return "FAIL"
    return "PARTIAL" if stats.parse_errors else "PASS"


# [L1] Detail Suffix Naming The Files That Could Not Be Fully Parsed
def _parse_note(stats: ReceiptStats) -> str:
    return f", {len(stats.parse_errors)} parse errors (partial)" if stats.parse_errors else ""


# [L1] Boundary Integrity Status And Detail
def _boundary_row(stats: ReceiptStats, violations: Sequence[Violation]) -> tuple[str, str]:
    canon02 = [entry for entry in violations if entry.rule == "CANON-02"]
    blocks = sum(1 for entry in canon02 if entry.level == "block")
    warns = len(canon02) - blocks
    scope = f" across {stats.pure_dirs_count} pure_dirs" if stats.pure_dirs_count > 0 else ""
    warn_note = f", {warns} warn" if warns else ""
    if blocks:
        return "FAIL", f"{blocks} CANON-02 violations{scope}{warn_note}"
    if warns or stats.boundaries_enabled:
        return "PASS", f"0 CANON-02 violations{scope}{warn_note}"
    return "Opt-in", "No pure_dirs configured in topdown.toml"


# [L1] Complexity Hotspot Row (None When No Hotspots)
def _hotspot_row(hotspots: tuple[CcHotspot, ...]) -> str | None:
    if not hotspots:
        return None
    files = len({entry.path for entry in hotspots})
    max_cc = max(entry.complexity for entry in hotspots)
    return (
        f"| **Complexity Hotspots (cognitive)** | Advisory | "
        f"{len(hotspots)} functions across {files} files (max cognitive={max_cc}) |"
    )


# [L1] Balance Row (None When No Balance Was Computed): B And F Shares, F Over Ceiling Marked
def _balance_row(balance: Balance | None) -> str | None:
    if balance is None:
        return None
    over = " (F over ceiling)" if balance.f_share > F_CEILING else ""
    status = (
        f"B {_percent(balance.b_share)} · F {_percent(balance.f_share)} "
        f"(F ceiling {_percent(F_CEILING, digits=0)}){over}"
    )
    details = (
        f"median body {balance.median_body} lines; "
        f"{balance.cap_hugging} units within {CAP_NEAR_LINES} lines of a cap"
    )
    if _cap_not_the_goal(balance):
        details += "; the cap is not the goal"
    return f"| **Balance** | {status} | {details} |"


# [L3] A Share Of One As A Percentage String
def _percent(share: float, *, digits: int = 1) -> str:
    return f"{share * 100:.{digits}f}%"


# [L3] More Than CAP_NOTE_COUNT Cap-Hugging Units, Or More Than CAP_NOTE_SHARE Of The Functions
def _cap_not_the_goal(balance: Balance) -> bool:
    return (
        balance.cap_hugging > CAP_NOTE_COUNT
        or balance.cap_hugging > CAP_NOTE_SHARE * balance.functions
    )
