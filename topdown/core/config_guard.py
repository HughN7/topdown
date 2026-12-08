"""Parse-before/after guard for topdown.toml edits: only the requested key may change (pure)."""

from __future__ import annotations

import copy
import math
import tomllib
from collections.abc import Callable, Mapping
from typing import NamedTuple

HAND_EDIT_LINE = "topdown.toml cannot be edited safely for {key} ({reason}). Edit {key} by hand."
INVALID_RESULT_REASON = "the edit would make invalid TOML: {error}"
MORE_THAN_KEY_REASON = "the edit would change more than that one setting"
MIXED_ENDINGS_REASON = "it mixes line endings"
ConfigEdit = tuple[str, object]


class Expectation(NamedTuple):
    """What one edit may change: drop `drop` keys from `section` (None: top level), set `sets`."""

    section: str | None
    drop: frozenset[str]
    sets: tuple[tuple[str, object], ...]


# The Text After All Edits, Or (None, Why) When One Would Make Invalid TOML Or Change More
# Than Its Own Key. `write` makes the edited text, `expect` says what that edit may change.
def edited_text(
    text: str,
    edits: tuple[ConfigEdit, ...],
    write: Callable[[str, str, object], tuple[str | None, str | None]],
    expect: Callable[[str, object], Expectation],
) -> tuple[str | None, str | None]:
    for key, value in edits:
        updated, error = write(text, key, value)
        if updated is None:
            return None, error
        reason = guard_reason(text, updated, expect(key, value))
        if reason is not None:
            return None, refusal_line(key, reason)
        text = updated
    return text, None


# Why `after` may not replace `before` (None when it differs from it by exactly the edit)
def guard_reason(before: str, after: str, expectation: Expectation) -> str | None:
    try:
        expected = expected_parse(tomllib.loads(before), expectation)
        written = tomllib.loads(after)
    except tomllib.TOMLDecodeError as exc:
        return INVALID_RESULT_REASON.format(error=exc)
    if expected is None or not same_value(written, expected):
        return MORE_THAN_KEY_REASON
    return None


# Why A Retired-Key Reset May Not Replace `before` (None When Only `key` Was Dropped Everywhere)
def retired_reset_reason(
    before_parsed: Mapping[str, object], after_text: str, *, key: str
) -> str | None:
    try:
        written = tomllib.loads(after_text)
    except tomllib.TOMLDecodeError as exc:
        return INVALID_RESULT_REASON.format(error=exc)
    if has_retired_key(written, key):
        return "inline table or dotted key must be deleted by hand"
    expected = copy.deepcopy(dict(before_parsed))
    expected.pop(key, None)
    thresholds = expected.get("thresholds")
    if isinstance(thresholds, dict):
        thresholds.pop(key, None)
    _strip_key_from_override_thresholds(expected.get("overrides"), key)
    return None if same_value(written, expected) else MORE_THAN_KEY_REASON


# True If `key` Still Exists In Top Level, [thresholds], Or Any [[overrides]].thresholds
def has_retired_key(parsed: Mapping[str, object], key: str) -> bool:
    if key in parsed:
        return True
    thresholds = parsed.get("thresholds")
    if isinstance(thresholds, dict) and key in thresholds:
        return True
    overrides = parsed.get("overrides")
    if not isinstance(overrides, list):
        return False
    return any(
        isinstance(entry, dict)
        and isinstance(entry.get("thresholds"), dict)
        and key in entry["thresholds"]
        for entry in overrides
    )


def _strip_key_from_override_thresholds(overrides: object, key: str) -> None:
    if not isinstance(overrides, list):
        return
    for entry in overrides:
        if isinstance(entry, dict) and isinstance(entry.get("thresholds"), dict):
            entry["thresholds"].pop(key, None)


# Equal Parsed Values Where nan Equals nan (nan != nan would refuse every file holding one);
# A type change (True vs 1, 1 vs 1.0) is still a difference. Explicit stack, no recursion.
def same_value(left: object, right: object) -> bool:
    pending = [(left, right)]
    while pending:
        first, second = pending.pop()
        if not _same_step(first, second, pending):
            return False
    return True


# One Pair Of Parsed Values: Equal Here (Their Parts Queued In `pending`) Or Not
def _same_step(first: object, second: object, pending: list[tuple[object, object]]) -> bool:
    if type(first) is not type(second):
        return False
    if isinstance(first, dict):
        if first.keys() != second.keys():
            return False
        pending.extend((first[name], second[name]) for name in first)
        return True
    if isinstance(first, list):
        if len(first) != len(second):
            return False
        pending.extend(zip(first, second))
        return True
    if isinstance(first, float) and math.isnan(first):
        return math.isnan(second)
    return first == second


# The Parsed File As It Should Read After One Edit: The Same Settings With Only The Edited
# Keys Changed (None When The Table It Belongs In Is Not A Table, As In An Array Of Tables)
def expected_parse(
    parsed: Mapping[str, object], expectation: Expectation
) -> dict[str, object] | None:
    expected = copy.deepcopy(dict(parsed))
    section, drop, sets = expectation
    if section is None:
        table: dict[str, object] = expected
    else:
        if section not in expected and not sets:  # Why: a reset on a missing table adds nothing
            return expected
        found = expected.setdefault(section, {})
        if not isinstance(found, dict):
            return None
        table = found
    for name in drop:
        table.pop(name, None)
    table.update(sets)
    return expected


# The Refusal Line For A Key: Names The Key To Edit By Hand And Why
def refusal_line(key: str, reason: str) -> str:
    return HAND_EDIT_LINE.format(key=key, reason=reason)


# Text With LF Line Endings, The Ending It Had ("\n" Or "\r\n"), And Why It Cannot Be
# Edited Safely (None): Mixed Or Lone-CR Endings Cannot Be Put Back As They Were
def split_line_endings(raw: str) -> tuple[str, str, str | None]:
    if "\r" not in raw:
        return raw, "\n", None
    lf_text = raw.replace("\r\n", "\n")
    if "\r" in lf_text or lf_text.count("\n") != raw.count("\r\n"):
        return raw, "\n", MIXED_ENDINGS_REASON
    return lf_text, "\r\n", None


# Put The Original Line Ending And Final-Newline Habit Back On Edited LF Text
def restore_line_endings(edited: str, original_lf: str, ending: str) -> str:
    if original_lf and not original_lf.endswith("\n"):
        edited = edited.removesuffix("\n")
    return edited.replace("\n", ending) if ending != "\n" else edited
