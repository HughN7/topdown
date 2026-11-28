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
            "symbol": _symbol_of_key(key),
            "message": messages[key],
            "count": count,
        }
        for key, count in sorted(counts.items())
    ]
    return {"version": BASELINE_VERSION, "generated_by": "topdown", "entries": entries}


# [L0] Suppress Up To The Recorded Count Per (path, rule, category, message) Multiset Key
def filter_with_baseline(
    violations: Sequence[Violation], baseline_counts: BaselineCounts
) -> BaselineFilterResult:
    budget = dict(baseline_counts)
    remaining: list[Violation] = []
    suppressed = 0
    for violation in violations:
        key = next((cand for cand in _candidate_keys(violation) if budget.get(cand, 0) > 0), None)
        if key is not None:
            budget[key] -= 1
            suppressed += 1
        else:
            remaining.append(violation)
    return BaselineFilterResult(remaining, suppressed)


# [L0] Validate A Decoded Baseline JSON Payload Into Multiset Counts
def parse_baseline_counts(
    raw_payload: object, source_label: str = "baseline"
) -> tuple[BaselineCounts | None, str | None]:
    if not isinstance(raw_payload, dict):
        return None, f"Invalid baseline {source_label}: expected a JSON object."
    version = raw_payload.get("version")
    if isinstance(version, bool) or version not in READABLE_VERSIONS:
        return None, f"Unsupported baseline version in {source_label}: expected {BASELINE_VERSION}."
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


# [L1] Keys A Violation May Match: Its Symbol Key, Then Its Legacy Message Key
def _candidate_keys(violation: Violation) -> tuple[BaselineKey, ...]:
    legacy = _key_for(violation, by_symbol=False)
    if not violation.symbol:
        return (legacy,)
    return (_key_for(violation, by_symbol=True), legacy)


# [L1] Stable Multiset Key: Normalized Path, Rule, Category, Unit Symbol (Message If Unknown)
def baseline_key(violation: Violation) -> BaselineKey:
    return _key_for(violation, by_symbol=bool(violation.symbol))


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
    ident = (
        f"{SYMBOL_PREFIX}{symbol}"
        if isinstance(symbol, str) and symbol
        else f"{MESSAGE_PREFIX}{normalize_baseline_message(str(message))}"
    )
    key = (normalize_baseline_path(str(path)), str(rule), str(category), ident)
    return BaselineEntry(key, count), None


# [L3] Unit Symbol Recorded In A Key, Empty For Message Keys
def _symbol_of_key(key: BaselineKey) -> str:
    return key[3].removeprefix(SYMBOL_PREFIX) if key[3].startswith(SYMBOL_PREFIX) else ""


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
