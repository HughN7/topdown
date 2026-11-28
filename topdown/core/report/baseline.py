"""Line-shift-resilient baseline ratchet (pure: callers pass relative POSIX paths, no I/O)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.models import Violation

BASELINE_VERSION = 2
READABLE_VERSIONS = (1, 2)
PAREN_LINE_PATTERN = re.compile(r"\s*\(line \d+\)")
BARE_LINE_PATTERN = re.compile(r"\bline \d+\b")

SYMBOL_PREFIX = "symbol:"
MESSAGE_PREFIX = "message:"
IDENT_SEPARATOR = ""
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


# [L0] Aggregate Violations Into A Deterministic Schema-v1 Baseline Payload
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


# [L0] Suppress Up To The Recorded Count Per Key: Symbol Match First, Then Message Match
def filter_with_baseline(
    violations: Sequence[Violation], baseline_counts: BaselineCounts
) -> BaselineFilterResult:
    budget = dict(baseline_counts)
    by_symbol, by_message = _index_entries(budget)
    remaining: list[Violation] = []
    suppressed = 0
    for violation in violations:
        key = _spendable_key(violation, budget, by_symbol, by_message)
        if key is not None:
            budget[key] -= 1
            suppressed += 1
        else:
            remaining.append(violation)
    return BaselineFilterResult(remaining, suppressed)


# [L2] Index Entry Keys By Their Symbol Slot And By Their Message Slot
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


# [L2] First Entry With Budget Left: Matching Symbol, Else Matching Message
def _spendable_key(
    violation: Violation,
    budget: BaselineCounts,
    by_symbol: dict[BaselineKey, list[BaselineKey]],
    by_message: dict[BaselineKey, list[BaselineKey]],
) -> BaselineKey | None:
    lookups = [(by_message, _key_for(violation, by_symbol=False))]
    if violation.symbol:
        lookups.insert(0, (by_symbol, _key_for(violation, by_symbol=True)))
    for index, lookup_key in lookups:
        for entry_key in index.get(lookup_key, ()):
            if budget.get(entry_key, 0) > 0:
                return entry_key
    return None


# [L0] Validate A Decoded Baseline JSON Payload Into Multiset Counts
def parse_baseline_counts(
    raw_payload: object, source_label: str = "baseline"
) -> tuple[BaselineCounts | None, str | None]:
    if not isinstance(raw_payload, dict):
        return None, f"Invalid baseline {source_label}: expected a JSON object."
    version = raw_payload.get("version")
    if isinstance(version, bool) or version not in READABLE_VERSIONS:
        return None, f"Unsupported baseline version in {source_label}: expected 1 or 2."
    raw_entries = raw_payload.get("entries")
    if not isinstance(raw_entries, list):
        return None, f"Invalid baseline {source_label}: 'entries' must be a list."
    counts: BaselineCounts = {}
    for raw_entry in raw_entries:
        entry, error = _parse_entry(raw_entry, source_label)
        if entry is None:
            return None, error
        counts[entry.key] = counts.get(entry.key, 0) + entry.count
    return counts, None


# [L1] Stable Multiset Key: Normalized Path, Rule, Category, Unit Symbol (Message If Unknown)
def baseline_key(violation: Violation) -> BaselineKey:
    if not violation.symbol:
        return _key_for(violation, by_symbol=False)
    symbol_key = _key_for(violation, by_symbol=True)
    message_slot = _key_for(violation, by_symbol=False)[3]
    return (*symbol_key[:3], f"{symbol_key[3]}{IDENT_SEPARATOR}{message_slot}")


# [L2] Key Whose Last Slot Is Either `symbol:<name>` Or `message:<line-free text>`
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


# [L1] Validate One Baseline Entry Object
def _parse_entry(raw_entry: object, source_label: str) -> tuple[BaselineEntry | None, str | None]:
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
    key = (normalize_baseline_path(str(path)), str(rule), str(category), ident)
    return BaselineEntry(key, count), None


# [L3] Symbol And Message Slots Of A Key Identity (Symbol Slot Empty For Message-Only Keys)
def _split_ident(ident: str) -> tuple[str, str]:
    symbol_slot, _, message_slot = ident.rpartition(IDENT_SEPARATOR)
    return symbol_slot, message_slot


# [L3] Unit Symbol Recorded In A Key Identity, Empty For Message-Only Keys
def _symbol_of_ident(ident: str) -> str:
    return _split_ident(ident)[0].removeprefix(SYMBOL_PREFIX)


# [L3] Drop `(line N)` References And Collapse Bare `line N` So Unrelated Edits Do Not Resurface
def normalize_baseline_message(message: str) -> str:
    return BARE_LINE_PATTERN.sub("line <N>", PAREN_LINE_PATTERN.sub("", message))


# [L3] Forward-Slash Relative Path (Pure String Normalization; No Filesystem Access)
def normalize_baseline_path(raw_path: str) -> str:
    slashed = raw_path.replace("\\", "/")
    parts = [part for part in slashed.split("/") if part and part != "."]
    joined = "/".join(parts)
    if slashed.startswith("/"):
        return "/" + joined
    return joined or "."
