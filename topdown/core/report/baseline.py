"""Line-shift-resilient baseline ratchet (pure: callers pass relative POSIX paths, no I/O)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import NamedTuple

from topdown.core.models import Violation

BASELINE_VERSION = 3
READABLE_VERSIONS = (1, 2, 3)
PAREN_LINE_PATTERN = re.compile(r"\s*\(line \d+\)")
BARE_LINE_PATTERN = re.compile(r"\bline \d+\b")

QUOTED_NAME = re.compile(r"'([^']+)'")
DEPTH_MEASURE_PATTERNS = (
    re.compile(r"\breaches call depth (\d+)\b"),
    re.compile(r"\bdepth unknown, at least (\d+)\b"),
)
LEGACY_SPLIT_RULES = frozenset(("CANON-01", "CANON-05"))
LEGACY_MARK = "v1:"
LEGACY_V2_MARK = "v2:"
MODULE_SYMBOL_PREFIX = "<module>"

SYMBOL_PREFIX = "symbol:"
MESSAGE_PREFIX = "message:"
IDENT_SEPARATOR = ""
GROWTH_MESSAGE = (
    "Baseline may only shrink: {count} new entries "
    "(first: {path} {rule}/{category} in {unit}). Fix them or pass --accept-new."
)
STALE_NOTE = (
    "note: {count} version-2 <module> baseline entries (first: {path}) match nothing now; "
    "their test file is measured per test. They are dropped when the baseline is rewritten."
)
STALE_MESSAGE = (
    " {count} version-2 <module> entries (first: {path}) match nothing now: their test file is "
    "measured per test, so those entries are dropped when the baseline is rewritten."
)
BaselineKey = tuple[str, str, str, str]
BaselineCounts = dict[BaselineKey, int]


class BaselineFilterResult(NamedTuple):
    """Violations remaining after baseline suppression and total suppressed count."""

    remaining: list[Violation]
    suppressed_count: int
    leftover: BaselineCounts  # budget each entry still has after every pass


class BaselineEntry(NamedTuple):
    """Validated baseline entry key and occurrence count."""

    key: BaselineKey
    count: int


# Aggregate Violations Into A Deterministic Baseline Payload (Current Schema Version)
def build_baseline_payload(violations: Sequence[Violation]) -> dict[str, object]:
    counts: BaselineCounts = {}
    messages: dict[BaselineKey, str] = {}
    for violation in violations:
        key = baseline_key(violation)
        counts[key] = counts.get(key, 0) + 1
        messages.setdefault(key, normalize_baseline_message(violation.message))
    entries = [
        {
            "path": key[0],
            "rule": key[1],
            "category": key[2],
            "symbol": _symbol_of_ident(key[3]),
            "message": messages[key],
            "count": count,
        }
        for key, count in sorted(counts.items())
    ]
    return {"version": BASELINE_VERSION, "generated_by": "topdown", "entries": entries}


# Multiset Counts Of Violations Under Their Stable Keys
def count_violations(violations: Sequence[Violation]) -> BaselineCounts:
    counts: BaselineCounts = {}
    for violation in violations:
        key = baseline_key(violation)
        counts[key] = counts.get(key, 0) + 1
    return counts


# Keys Whose New Occurrences The Recorded Counts Cannot Absorb, Under The Same Three Passes
def grown_keys(old: BaselineCounts, new: Mapping[BaselineKey, int]) -> tuple[BaselineKey, ...]:
    probes: list[Violation] = []
    for key, count in sorted(new.items()):
        probes.extend([_probe_for(key)] * count)
    unmatched = filter_with_baseline(probes, old).remaining
    return tuple(dict.fromkeys(baseline_key(probe) for probe in unmatched))


# Keys Of The Violations No Recorded Entry Absorbs, Old `#N` Symbols Included
def grown_keys_for(old: BaselineCounts, violations: Sequence[Violation]) -> tuple[BaselineKey, ...]:
    unmatched = filter_with_baseline(violations, old).remaining
    return tuple(dict.fromkeys(baseline_key(violation) for violation in unmatched))


# Version-2 `<module>` Entries Nothing Absorbs Any More: Their Unit Was Split Into Test
# Units
def stale_entries(counts: BaselineCounts, violations: Sequence[Violation]) -> list[BaselineKey]:
    return stale_from_leftover(counts, filter_with_baseline(violations, counts).leftover)


# The Same Entries Read Off A Filter Result's Leftover Budget (An Entry Part Used Still Counts)
def stale_from_leftover(counts: BaselineCounts, budget: BaselineCounts) -> list[BaselineKey]:
    return sorted(
        key
        for key, count in counts.items()
        if key[3].startswith(LEGACY_V2_MARK)
        and _symbol_of_ident(key[3]).startswith(MODULE_SYMBOL_PREFIX)
        and budget[key] > 0
    )


# Refusal Text For A Rewrite That Would Grow The Baseline, Naming The First Grown Entry
def growth_message(grown: Sequence[BaselineKey], stale: Sequence[BaselineKey] = ()) -> str:
    path, rule, category, ident = grown[0]
    unit = _symbol_of_ident(ident) or _split_ident(ident)[1].removeprefix(MESSAGE_PREFIX)
    text = GROWTH_MESSAGE.format(
        count=len(grown), path=path, rule=rule, category=category, unit=unit
    )
    if not stale:
        return text
    return text + STALE_MESSAGE.format(count=len(stale), path=stale[0][0])


# Stand-In Violation Rebuilt From A Key, So The Ordinary Passes Can Match It
def _probe_for(key: BaselineKey) -> Violation:
    path, rule, category, ident = key
    symbol_slot, message_slot = _split_ident(ident)
    return Violation(
        path,
        0,
        rule,
        message_slot.removeprefix(MESSAGE_PREFIX),
        category,
        symbol=symbol_slot.removeprefix(SYMBOL_PREFIX),
    )


# Suppress Up To The Recorded Count Per Key: Symbol, Message, Moved-File, v1, v2 Old-Symbol
def filter_with_baseline(
    violations: Sequence[Violation], baseline_counts: BaselineCounts
) -> BaselineFilterResult:
    budget = dict(baseline_counts)
    by_symbol, by_message = _index_entries(budget)
    by_unit = _index_by_unit(budget)
    by_old = _index_old_symbols(budget)
    matched: set[int] = set()
    for lookup in (
        lambda violation: _symbol_candidates(violation, by_symbol),
        lambda violation: by_message.get(_key_for(violation, by_symbol=False), ()),
        lambda violation: _moved_candidates(violation, by_unit),
        lambda violation: _legacy_candidates(violation, budget),
        lambda violation: _old_symbol_candidates(violation, by_old),
    ):
        matched |= _spend_pass(violations, matched, budget, lookup)
    remaining = [item for position, item in enumerate(violations) if position not in matched]
    return BaselineFilterResult(remaining, len(matched), budget)


# Spend Budget For Each Still-Unmatched Violation Via One Lookup; Positions Newly Matched
def _spend_pass(
    violations: Sequence[Violation],
    matched: set[int],
    budget: BaselineCounts,
    lookup: Callable[[Violation], Sequence[BaselineKey]],
) -> set[int]:
    spent: set[int] = set()
    for position, violation in enumerate(violations):
        if position in matched:
            continue
        key = next(
            (
                entry
                for entry in lookup(violation)
                if budget.get(entry, 0) > 0 and not _grew_since_baseline(violation, entry)
            ),
            None,
        )
        if key is not None:
            budget[key] -= 1
            spent.add(position)
    return spent


# True When A Baseline Entry Records A Numeric Call Depth And The Violation Exceeds It
def _grew_since_baseline(violation: Violation, entry: BaselineKey) -> bool:
    unmarked = entry[3].removeprefix(LEGACY_MARK).removeprefix(LEGACY_V2_MARK)
    recorded_message = unmarked.rpartition(IDENT_SEPARATOR)[2].removeprefix(MESSAGE_PREFIX)
    recorded = next(
        (
            int(match.group(1))
            for pattern in DEPTH_MEASURE_PATTERNS
            if (match := pattern.search(recorded_message)) is not None
        ),
        None,
    )
    if recorded is None:
        return False
    current = violation.measure
    if current is None:
        current = next(
            (
                int(match.group(1))
                for pattern in DEPTH_MEASURE_PATTERNS
                if (match := pattern.search(violation.message)) is not None
            ),
            None,
        )
    return current is not None and current > recorded


# Index Entry Keys By Their Symbol Slot And By Their Message Slot
def _index_entries(
    budget: BaselineCounts,
) -> tuple[dict[BaselineKey, list[BaselineKey]], dict[BaselineKey, list[BaselineKey]]]:
    by_symbol: dict[BaselineKey, list[BaselineKey]] = {}
    by_message: dict[BaselineKey, list[BaselineKey]] = {}
    for key in budget:
        symbol_slot, message_slot = _split_ident(key[3])
        if symbol_slot:
            by_symbol.setdefault((*key[:3], symbol_slot), []).append(key)
        by_message.setdefault((*key[:3], message_slot), []).append(key)
    return by_symbol, by_message


# Symbol-Bearing Entry Keys By (Rule, Category, Identity), Path Ignored, For Moved Files
def _index_by_unit(budget: BaselineCounts) -> dict[tuple[str, str, str], list[BaselineKey]]:
    by_unit: dict[tuple[str, str, str], list[BaselineKey]] = {}
    for key in budget:
        ident = key[3].removeprefix(LEGACY_V2_MARK)
        if ident.startswith(SYMBOL_PREFIX):
            by_unit.setdefault((key[1], key[2], ident), []).append(key)
    return by_unit


# Version-2 Entry Keys By (Path, Rule, Category, Symbol Slot): Where Old `#N` Names Live
def _index_old_symbols(budget: BaselineCounts) -> dict[BaselineKey, list[BaselineKey]]:
    by_old: dict[BaselineKey, list[BaselineKey]] = {}
    for key in budget:
        if key[3].startswith(LEGACY_V2_MARK):
            symbol_slot = _split_ident(key[3])[0]
            by_old.setdefault((*key[:3], symbol_slot), []).append(key)
    return by_old


# Version-2 Entries Recorded Under The Violation's Old `Enclosing#N` Symbol (Never v3)
def _old_symbol_candidates(
    violation: Violation, by_old: dict[BaselineKey, list[BaselineKey]]
) -> Sequence[BaselineKey]:
    if not violation.legacy_symbol:
        return ()
    slot = (
        normalize_baseline_path(violation.path),
        violation.rule,
        violation.category or "",
        f"{SYMBOL_PREFIX}{violation.legacy_symbol}",
    )
    return by_old.get(slot, ())


# Entries For The Same Unit (Symbol And Message) Recorded Under Another Path: A Moved File
def _moved_candidates(
    violation: Violation, by_unit: dict[tuple[str, str, str], list[BaselineKey]]
) -> Sequence[BaselineKey]:
    if not violation.symbol:
        return ()
    message = normalize_baseline_message(violation.message)
    ident = f"{SYMBOL_PREFIX}{violation.symbol}{IDENT_SEPARATOR}{MESSAGE_PREFIX}{message}"
    return by_unit.get((violation.rule, violation.category or "", ident), ())


# Entries Recorded Under The Violation's Own Symbol (Empty When It Has No Symbol)
def _symbol_candidates(
    violation: Violation, by_symbol: dict[BaselineKey, list[BaselineKey]]
) -> Sequence[BaselineKey]:
    if not violation.symbol:
        return ()
    slot = (
        normalize_baseline_path(violation.path),
        violation.rule,
        violation.category or "",
        f"{SYMBOL_PREFIX}{violation.symbol}",
    )
    return by_symbol.get(slot, ())


# v1 Entries Of A Split Rule (CANON-01/CANON-05): Same Path And Rule, Named Unit First
def _legacy_candidates(violation: Violation, budget: BaselineCounts) -> list[BaselineKey]:
    if violation.rule not in LEGACY_SPLIT_RULES:
        return []
    path = normalize_baseline_path(violation.path)
    pool = [
        key
        for key in budget
        if key[3].startswith(LEGACY_MARK) and key[0] == path and key[1] == violation.rule
    ]
    unit = violation.symbol or _first_quoted(violation.message)
    return sorted(pool, key=lambda key: _first_quoted(key[3]) != unit)


# First 'quoted' Name In A Message, Empty When There Is None
def _first_quoted(text: str) -> str:
    match = QUOTED_NAME.search(text)
    return match.group(1) if match else ""


# Validate A Decoded Baseline JSON Payload Into Multiset Counts
def parse_baseline_counts(
    raw_payload: object, source_label: str = "baseline"
) -> tuple[BaselineCounts | None, str | None]:
    if not isinstance(raw_payload, dict):
        return None, f"Invalid baseline {source_label}: expected a JSON object."
    version = raw_payload.get("version")
    if isinstance(version, bool) or version not in READABLE_VERSIONS:
        return None, f"Unsupported baseline version in {source_label}: expected 1, 2 or 3."
    raw_entries = raw_payload.get("entries")
    if not isinstance(raw_entries, list):
        return None, f"Invalid baseline {source_label}: 'entries' must be a list."
    counts: BaselineCounts = {}
    for raw_entry in raw_entries:
        entry, error = _parse_entry(raw_entry, source_label, version)
        if entry is None:
            return None, error
        counts[entry.key] = counts.get(entry.key, 0) + entry.count
    return counts, None


# Stable Multiset Key: Normalized Path, Rule, Category, Unit Symbol (Message If Unknown)
def baseline_key(violation: Violation) -> BaselineKey:
    if not violation.symbol:
        return _key_for(violation, by_symbol=False)
    symbol_key = _key_for(violation, by_symbol=True)
    message_slot = _key_for(violation, by_symbol=False)[3]
    return (*symbol_key[:3], f"{symbol_key[3]}{IDENT_SEPARATOR}{message_slot}")


# Key Whose Last Slot Is Either `symbol:<name>` Or `message:<line-free text>`
def _key_for(violation: Violation, *, by_symbol: bool) -> BaselineKey:
    ident = (
        f"{SYMBOL_PREFIX}{violation.symbol}"
        if by_symbol
        else f"{MESSAGE_PREFIX}{normalize_baseline_message(violation.message)}"
    )
    return (
        normalize_baseline_path(violation.path),
        violation.rule,
        violation.category or "",
        ident,
    )


# Validate One Baseline Entry Object
def _parse_entry(
    raw_entry: object, source_label: str, version: int = BASELINE_VERSION
) -> tuple[BaselineEntry | None, str | None]:
    if not isinstance(raw_entry, dict):
        return None, f"Invalid baseline entry in {source_label}: expected an object."
    path = raw_entry.get("path")
    rule = raw_entry.get("rule")
    category = raw_entry.get("category")
    message = raw_entry.get("message")
    count = raw_entry.get("count")
    if not all(isinstance(text, str) for text in (path, rule, category, message)):
        return None, (
            f"Invalid baseline entry in {source_label}: "
            "path, rule, category, and message must be strings."
        )
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        return None, f"Invalid baseline entry in {source_label}: count must be a positive integer."
    symbol = raw_entry.get("symbol")
    message_slot = f"{MESSAGE_PREFIX}{normalize_baseline_message(str(message))}"
    ident = (
        f"{SYMBOL_PREFIX}{symbol}{IDENT_SEPARATOR}{message_slot}"
        if isinstance(symbol, str) and symbol
        else message_slot
    )
    if version == 1:
        ident = f"{LEGACY_MARK}{ident}"
    if version == 2:
        ident = f"{LEGACY_V2_MARK}{ident}"
    key = (normalize_baseline_path(str(path)), str(rule), str(category), ident)
    return BaselineEntry(key, count), None


# Unit Symbol Recorded In A Key Identity, Empty For Message-Only Keys
def _symbol_of_ident(ident: str) -> str:
    return _split_ident(ident)[0].removeprefix(SYMBOL_PREFIX)


# Symbol And Message Slots Of A Key Identity (Symbol Slot Empty For Message-Only Keys)
def _split_ident(ident: str) -> tuple[str, str]:
    unmarked = ident.removeprefix(LEGACY_MARK).removeprefix(LEGACY_V2_MARK)
    symbol_slot, _, message_slot = unmarked.rpartition(IDENT_SEPARATOR)
    return symbol_slot, message_slot


# Drop `(line N)` References And Collapse Bare `line N` So Unrelated Edits Do Not Resurface
def normalize_baseline_message(message: str) -> str:
    return BARE_LINE_PATTERN.sub("line <N>", PAREN_LINE_PATTERN.sub("", message))


# Forward-Slash Relative Path (Pure String Normalization; No Filesystem Access)
def normalize_baseline_path(raw_path: str) -> str:
    slashed = raw_path.replace("\\", "/")
    parts = [part for part in slashed.split("/") if part and part != "."]
    joined = "/".join(parts)
    if slashed.startswith("/"):
        return "/" + joined
    return joined or "."
