"""Shared HEAD comparison for the hook and `check --changed`: the findings new against HEAD."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from topdown.core.models import ParsedFile, Violation
from topdown.core.report.diff_findings import (
    FRAGMENT_KEYS,
    callers_by_symbol,
    inherit_split_levels,
    new_findings,
    unit_fingerprints,
)


# [L0] Findings New Against HEAD (Plus Kept Extras) With Split Levels; Hook And Check Use It
def new_since_head(
    current: Sequence[Violation],
    head: Sequence[Violation],
    *,
    parsed: ParsedFile,
    head_prints: Mapping[str, str],
    keep: Sequence[Violation] = (),
) -> tuple[Violation, ...]:
    fresh = new_findings(
        current, head, current_prints=unit_fingerprints(parsed), head_prints=head_prints
    )
    chosen = {id(entry) for entry in (*fresh, *keep)}
    reported = tuple(entry for entry in current if id(entry) in chosen)
    has_fragment = any((entry.rule, entry.category) in FRAGMENT_KEYS for entry in reported)
    callers = callers_by_symbol(parsed) if has_fragment else {}
    return inherit_split_levels(
        reported, head, callers=callers, head_symbols=frozenset(head_prints)
    )


# [L0] Whether A Unit Is New Or Its Fingerprint Differs From HEAD's (Rename-Blind By Design)
def unit_changed(symbol: str, current: Mapping[str, str], head: Mapping[str, str]) -> bool:
    return symbol not in head or current.get(symbol) != head[symbol]
