"""Pure HEAD-diff layer: new findings against HEAD and units touched by a diff (spec 11.1)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from itertools import chain
from typing import NamedTuple

from topdown.core.ir.unit_symbols import MODULE_SYMBOL, UnitSpan, decision_spans, symbol_for_line
from topdown.core.models import FunctionEntry, ParsedBlock, ParsedFile, Violation
from topdown.core.rules.fragment_tree import all_functions, call_sites, innermost_function

Matcher = Callable[[Violation, Violation], bool]
Hunk = tuple[int, int]
SYMBOL_PREFIX = "module:"
ORDER_SUFFIX = re.compile(r"~\d+$")
NAME_SPLIT = re.compile(r"::|[./#]")
WHITESPACE = re.compile(r"\s+")
NEWLINE = chr(10)
# Length and complexity findings a fragmenting split can resolve (spec 11.7).
SPLIT_SOURCE_KEYS = frozenset(
    {
        ("CANON-01", "fn-lines"),
        ("CANON-01", "fn-target"),
        ("CANON-05", "nesting-depth"),
        ("CANON-05", "nesting-max"),
        ("CANON-05", "complexity"),
    }
)
FRAGMENT_KEYS = frozenset({("LLM-01", "trampoline"), ("LLM-01", "single-use-tiny")})
LEVEL_RANK = {"warn": 0, "block": 1}
INHERITED_SUFFIX = " (split off {callers} to resolve {key}; the cut must pay for itself)"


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
        for spans in decision_spans(block):  # both test-file decisions: the hooks judge two configs
            prints.update({span.symbol: _fingerprint(block, span) for span in spans})
    return prints


# [L2] Hash Of One Unit's Source After Normalization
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
        position = next(
            (index for index, entry in enumerate(remaining) if matches(finding, entry)), None
        )
        if position is None:
            unclaimed.append(finding)
            continue
        remaining.pop(position)
    return unclaimed, remaining


# [L2] Same Rule And Category On The Same Non-Empty Unit Symbol, Unless The Measure Grew Since HEAD
def _same_symbol(finding: Violation, candidate: Violation) -> bool:
    if not finding.symbol or _grew(finding, candidate):
        return False
    return finding.symbol == candidate.symbol and _same_rule(finding, candidate)


# [L2] Same Rule And Category, Where The HEAD Unit's Body Fingerprint Equals The Current Unit's,
# Unless The Measure Grew (A Reflow Keeps The Fingerprint but Adds Lines)
def _same_fingerprint(
    finding: Violation,
    candidate: Violation,
    *,
    current_prints: Mapping[str, str],
    head_prints: Mapping[str, str],
) -> bool:
    current_print = current_prints.get(finding.symbol)
    if current_print is None or _grew(finding, candidate):
        return False
    return current_print == head_prints.get(candidate.symbol) and _same_rule(finding, candidate)


# [L3] Whether A Finding's Measured Value Is Larger Than Its HEAD Counterpart's (Both Measured)
def _grew(finding: Violation, candidate: Violation) -> bool:
    if finding.measure is None or candidate.measure is None:
        return False
    return finding.measure > candidate.measure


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
    touched_symbols: set[str] = set()
    for span in spans:
        # Inclusive line intersection of the unit span with any changed hunk.
        if any(span.start_line <= end and start <= span.end_line for start, end in hunks):
            touched_symbols.add(span.symbol)
    return tuple(
        finding
        for finding in current
        if finding.symbol == MODULE_SYMBOL or finding.symbol in touched_symbols
    )


# [L0] Fragmenting Splits Take The Highest HEAD Level Of The Length/Complexity Finding Replaced
def inherit_split_levels(
    new: Sequence[Violation],
    head: Sequence[Violation],
    *,
    callers: Mapping[str, frozenset[str]],
    head_symbols: frozenset[str],
) -> tuple[Violation, ...]:
    replaced = _split_sources_by_symbol(head)
    return tuple(
        _inherit_one(entry, callers=callers, head_symbols=head_symbols, replaced=replaced)
        for entry in new
    )


# [L1] HEAD Length/Complexity Findings Grouped By The Unit Symbol They Belong To
def _split_sources_by_symbol(head: Sequence[Violation]) -> dict[str, list[Violation]]:
    grouped: dict[str, list[Violation]] = {}
    for entry in head:
        if (entry.rule, entry.category) in SPLIT_SOURCE_KEYS:
            grouped.setdefault(entry.symbol, []).append(entry)
    return grouped


# [L1] A New Fragment Takes The Level And Suffix Of The HEAD Split Finding It Resolves
def _inherit_one(
    entry: Violation,
    *,
    callers: Mapping[str, frozenset[str]],
    head_symbols: frozenset[str],
    replaced: Mapping[str, list[Violation]],
) -> Violation:
    if (entry.rule, entry.category) not in FRAGMENT_KEYS or entry.symbol in head_symbols:
        return entry
    caller_symbols = callers.get(entry.symbol, frozenset())
    driver = _driving_finding(caller_symbols, replaced)
    if driver is None:
        return entry
    callers_text = ", ".join(f"'{symbol}'" for symbol in sorted(caller_symbols))
    key = f"{driver.rule}/{driver.category}"
    suffix = INHERITED_SUFFIX.format(callers=callers_text, key=key)
    level = max(entry.level, driver.level, key=_level_rank)
    return replace(entry, level=level, message=entry.message + suffix)


# [L2] Highest-Level HEAD Split Finding Across The Callers; None Unless Every Caller Had One
def _driving_finding(
    caller_symbols: frozenset[str], replaced: Mapping[str, list[Violation]]
) -> Violation | None:
    if not caller_symbols or any(symbol not in replaced for symbol in caller_symbols):
        return None
    found = list(chain.from_iterable(replaced[symbol] for symbol in sorted(caller_symbols)))
    return max(found, key=lambda entry: _level_rank(entry.level))


# [L3] Numeric Rank Of A Level Name, For Choosing The Higher Of Two
def _level_rank(level: str) -> int:
    return LEVEL_RANK[level]


# [L0] Unit Symbol -> Symbols Of The Units That Call It, Over Every Function (Methods Included)
def callers_by_symbol(parsed: ParsedFile) -> dict[str, frozenset[str]]:
    callers: dict[str, set[str]] = {}
    for block in parsed.blocks:
        for callee, caller in _block_call_edges(block):
            callers.setdefault(callee, set()).add(caller)
    return {callee: frozenset(names) for callee, names in callers.items()}


# [L1] (Callee Symbol, Caller Symbol) Pairs For Every Function Of One Block
def _block_call_edges(block: ParsedBlock) -> list[tuple[str, str]]:
    edges: list[tuple[str, str]] = []
    for spans in decision_spans(block):
        for entry in all_functions(block):
            edges.extend(_entry_call_edges(block, spans, entry))
    return edges


# [L2] (Callee Symbol, Caller Symbol) For Each Call Of One Function; Its Own Recursion Is Skipped
def _entry_call_edges(
    block: ParsedBlock, spans: Sequence[UnitSpan], entry: FunctionEntry
) -> list[tuple[str, str]]:
    callee = symbol_for_line(spans, entry.start_line)
    edges: list[tuple[str, str]] = []
    for site in call_sites(block, entry.name):
        caller = innermost_function(block, site.start_byte)
        if caller is entry:
            continue
        caller_symbol = (
            MODULE_SYMBOL if caller is None else symbol_for_line(spans, caller.start_line)
        )
        edges.append((callee, caller_symbol))
    return edges
