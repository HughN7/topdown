"""Pure HEAD-diff layer: new findings against HEAD and units touched by a diff (spec 11.1)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import NamedTuple

from topdown.core.ir.unit_symbols import MODULE_SYMBOL, UnitSpan, unit_spans
from topdown.core.models import ParsedBlock, ParsedFile, Violation

Matcher = Callable[[Violation, Violation], bool]
Hunk = tuple[int, int]
SYMBOL_PREFIX = "module:"
ORDER_SUFFIX = re.compile(r"~\d+$")
NAME_SPLIT = re.compile(r"::|[./#]")
WHITESPACE = re.compile(r"\s+")
NEWLINE = chr(10)


class HookVerdict(NamedTuple):
    """What the hook reports for one edit: blocking findings, non-blocking context, notices.

    `skipped` names the phases the time budget cut short (empty when nothing was skipped).
    `syntax_blocked` is a syntax error this edit introduced; `partial` marks a check that ran on a
    partial tree or without the HEAD comparison.
    """

    blocking: tuple[Violation, ...]
    context: tuple[Violation, ...]
    notices: tuple[str, ...]
    preexisting: int = 0
    skipped: tuple[str, ...] = ()
    syntax_blocked: bool = False
    partial: bool = False


# [L0] Symbol -> Stable Hash Of The Unit's Normalized Text (Comments, Whitespace, Own Name Removed)
def unit_fingerprints(parsed: ParsedFile) -> dict[str, str]:
    prints: dict[str, str] = {}
    for block in parsed.blocks:
        for span in unit_spans(block):
            prints[span.symbol] = _fingerprint(block, span)
    return prints


# [L1] Hash Of One Unit's Source After Normalization
def _fingerprint(block: ParsedBlock, span: UnitSpan) -> str:
    kept = (
        line
        for number, line in enumerate(block.raw_lines, start=1)
        if span.start_line <= number <= span.end_line and number not in block.comment_lines
    )
    text = _without_name(NEWLINE.join(kept), leaf_name(span.symbol))
    return hashlib.sha1(WHITESPACE.sub("", text).encode("utf-8")).hexdigest()


# [L3] Final Name Segment Of A Qualified Symbol, Without Overload Signature Or Order Suffix
def leaf_name(symbol: str) -> str:
    bare = ORDER_SUFFIX.sub("", symbol.removeprefix(SYMBOL_PREFIX).split("/", 1)[0])
    return NAME_SPLIT.split(bare)[-1]


# [L3] Text With Whole-Word Occurrences Of The Unit's Own Name Removed
def _without_name(text: str, name: str) -> str:
    if not name.isidentifier():
        return text
    return re.sub(rf"\b{re.escape(name)}\b", "", text)


# [L0] Current Findings With No HEAD Counterpart: Same Symbol Claims First, Then Same Fingerprint
def new_findings(
    current: Sequence[Violation],
    head: Sequence[Violation],
    *,
    current_prints: Mapping[str, str],
    head_prints: Mapping[str, str],
) -> tuple[Violation, ...]:
    unmatched_by_symbol, head_pool = _claim(current, head, _same_symbol)
    same_print = partial(_same_fingerprint, current_prints=current_prints, head_prints=head_prints)
    unmatched, _ = _claim(unmatched_by_symbol, head_pool, same_print)
    return tuple(unmatched)


# [L1] Pair Each Finding With The First Unclaimed HEAD Finding It Matches; Return Leftovers
def _claim(
    findings: Sequence[Violation], pool: Sequence[Violation], matches: Matcher
) -> tuple[list[Violation], list[Violation]]:
    unclaimed: list[Violation] = []
    remaining = list(pool)
    for finding in findings:
        position = _first_match(finding, remaining, matches)
        if position is None:
            unclaimed.append(finding)
            continue
        remaining.pop(position)
    return unclaimed, remaining


# [L3] Index Of The First Pool Entry The Finding Matches, None When Nothing Matches
def _first_match(finding: Violation, pool: Sequence[Violation], matches: Matcher) -> int | None:
    return next(
        (index for index, candidate in enumerate(pool) if matches(finding, candidate)), None
    )


# [L2] Same Rule And Category On The Same Non-Empty Unit Symbol
def _same_symbol(finding: Violation, candidate: Violation) -> bool:
    if not finding.symbol:
        return False
    return finding.symbol == candidate.symbol and _same_rule(finding, candidate)


# [L2] Same Rule And Category, Where The HEAD Unit's Body Fingerprint Equals The Current Unit's
def _same_fingerprint(
    finding: Violation,
    candidate: Violation,
    *,
    current_prints: Mapping[str, str],
    head_prints: Mapping[str, str],
) -> bool:
    current_print = current_prints.get(finding.symbol)
    if current_print is None:
        return False
    return current_print == head_prints.get(candidate.symbol) and _same_rule(finding, candidate)


# [L3] Same Rule Id And Category
def _same_rule(finding: Violation, candidate: Violation) -> bool:
    return finding.rule == candidate.rule and finding.category == candidate.category


# [L0] Findings Whose Unit Span Intersects A Changed Hunk; Module Findings Touch On Any Hunk
def touched_findings(
    current: Sequence[Violation],
    spans: Sequence[UnitSpan],
    hunks: Sequence[Hunk],
) -> tuple[Violation, ...]:
    if not hunks:
        return ()
    touched_symbols = {span.symbol for span in spans if _span_touched(span, hunks)}
    return tuple(
        finding
        for finding in current
        if finding.symbol == MODULE_SYMBOL or finding.symbol in touched_symbols
    )


# [L3] Inclusive Line Intersection Of A Unit Span With Any Changed Hunk
def _span_touched(span: UnitSpan, hunks: Sequence[Hunk]) -> bool:
    return any(span.start_line <= end and start <= span.end_line for start, end in hunks)
