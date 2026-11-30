"""Harness part: taste rules, the ceiling and drift-floor files, and limits proposed from rates."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from topdown.core.rule_table import ROWS_BY_KEY

TASTE_RULES = frozenset(
    {
        "CANON-01/order",
        "CANON-01/fn-lines",
        "CANON-01/type-lines",
        "CANON-01/fn-target",
        "CANON-01/type-target",
        "CANON-01/file-target",
        "CANON-01/call-depth",
        "CANON-01/tier-tag",
    }
)
PHASE3_RULES: tuple[str, ...] = (
    "CANON-05/recursion",
    "CANON-05/complex-comprehension",
    "CANON-07/edit-narration",
    "LLM-06/dead-param",
    "LLM-01/trampoline",
    "LLM-01/single-use-tiny",
    "CANON-02/io-call",
    "LLM-02/quiet-fallback",
    "LLM-08/duplicate-function",
)
CEILING_HEADROOM = 1.1  # a proposed ceiling sits this far above the tuning rate
FLOOR_SHARE = 0.5  # a proposed drift floor is this share of the tuning rate
MIN_CEILING = 0.1
MIN_FLOOR = 0.01


# [L2] Rules Whose Measured Rate Exceeds Their Ceiling; Taste Rules And Unlisted Rules Never Count
def over_ceiling(
    measured: dict[str, dict[str, float]],
    ceilings: dict[str, dict[str, float]],
    taste: frozenset[str],
) -> list[str]:
    breaches: list[str] = []
    for language, rates in sorted(measured.items()):
        breaches.extend(
            f"{language} {rule_key}: {rates[rule_key]:.2f} > ceiling {ceiling:.2f}"
            for rule_key, ceiling in sorted(ceilings.get(language, {}).items())
            if rule_key not in taste and rule_key in rates and rates[rule_key] > ceiling
        )
    return breaches


# [L2] Rules Whose Measured Rate Fell Below Their Drift Floor; A Rule Absent From Measure Is 0
def under_drift_floor(
    measured: dict[str, dict[str, float]],
    floors: dict[str, dict[str, float]],
    taste: frozenset[str],
) -> list[str]:
    breaches: list[str] = []
    # A floor for a language not measured in this run (pin removed) has nothing to check
    for language, rates in sorted(measured.items()):
        breaches.extend(
            f"{language} {rule_key}: {rates.get(rule_key, 0.0):.2f} < drift floor {floor:.2f}"
            for rule_key, floor in sorted(floors.get(language, {}).items())
            if rule_key not in taste and rates.get(rule_key, 0.0) < floor
        )
    return breaches


# [L1] Per-Language Ceilings From ceilings.json; A Missing Entry Means The Rule Is Not Gated
def load_ceilings(path: Path) -> dict[str, dict[str, float]]:
    return validate_ceilings(json.loads(path.read_text(encoding="utf-8")))


# [L1] Per-Language Drift Floors From drift_floors.json; A Missing Entry Means No Floor
def load_drift_floors(path: Path) -> dict[str, dict[str, float]]:
    return validate_ceilings(json.loads(path.read_text(encoding="utf-8")), "drift_floors.json")


# [L2] Check A Rate File Is {language: {rule_key: number}}; Anything Else Is A ValueError (Exit 2)
def validate_ceilings(raw: object, name: str = "ceilings.json") -> dict[str, dict[str, float]]:
    if not isinstance(raw, dict):
        raise ValueError(f"{name} must be an object of {{language: {{rule_key: number}}}}")
    return {language: _ceiling_limits(language, limits, name) for language, limits in raw.items()}


# [L3] One Language's Rule Keys Mapped To Floats; A Non-Dict Or Non-Number Is A ValueError
def _ceiling_limits(language: str, limits: object, name: str) -> dict[str, float]:
    if not isinstance(limits, dict):
        raise ValueError(f"{name}: {language!r} must map rule keys to numbers")
    for rule_key, ceiling in limits.items():
        if isinstance(ceiling, bool) or not isinstance(ceiling, int | float):
            raise ValueError(f"{name}: {language}/{rule_key} must be a number")
    return {key: float(value) for key, value in limits.items()}


# [L1] Proposed Ceiling For A Measured Rate: Headroom Above It, Rounded Up To 0.1, Never Below 0.1
def propose_ceiling(rate: float) -> float:
    return max(MIN_CEILING, math.ceil(round(rate * CEILING_HEADROOM * 10, 6)) / 10)


# [L1] Proposed Drift Floor For A Measured Rate: Its Share Rounded Down To 0.01; None Below 0.01
def propose_floor(rate: float) -> float | None:
    floor = math.floor(round(rate * FLOOR_SHARE * 100, 6)) / 100
    return floor if floor >= MIN_FLOOR else None


# [L2] Current Limits With Each Listed Key Re-Proposed For The Measured Languages It Applies To
def merged_limits(
    current: Mapping[str, Mapping[str, float]],
    rates: Mapping[str, Mapping[str, float]],
    keys: Iterable[str],
    languages_of: Mapping[str, tuple[str, ...]],
    *,
    propose: Callable[[float], float | None],
) -> dict[str, dict[str, float]]:
    merged = {language: dict(entries) for language, entries in current.items()}
    for key in keys:
        measured = [language for language in languages_of[key] if language in rates]
        for language in measured:
            _set_limit(merged, language, key, propose(rates[language].get(key, 0.0)))
    return {language: dict(sorted(merged[language].items())) for language in sorted(merged)}


# [L3] Set One Limit To Its Proposal, Or Remove It When The Proposal Is None
def _set_limit(
    merged: dict[str, dict[str, float]], language: str, key: str, value: float | None
) -> None:
    if value is not None:
        merged.setdefault(language, {})[key] = value
    elif language in merged:
        merged[language].pop(key, None)


# [L2] Rule Keys To Propose Limits For: `--keys` Or Every Key In Either File, Never Taste Rules
def limit_keys(
    text: str | None,
    ceilings: Mapping[str, Mapping[str, float]],
    floors: Mapping[str, Mapping[str, float]],
) -> list[str]:
    if text is None:
        keys = _keys_in_files(ceilings, floors)
    else:
        keys = [key.strip() for key in text.split(",") if key.strip()]
    return [key for key in keys if key not in TASTE_RULES]


# [L3] Every Rule Key Named In Either Limits Table, Sorted
def _keys_in_files(
    ceilings: Mapping[str, Mapping[str, float]], floors: Mapping[str, Mapping[str, float]]
) -> list[str]:
    names: set[str] = set()
    for table in (ceilings, floors):
        for entries in table.values():
            names.update(entries)
    return sorted(names)


# [L2] The Languages Each Rule Key Applies To, From The Rule Table; Unknown Keys Are A RuntimeError
def rule_languages(keys: Sequence[str]) -> dict[str, tuple[str, ...]]:
    unknown = sorted(set(keys) - set(ROWS_BY_KEY))
    if unknown:
        raise RuntimeError(f"no such rule key(s) in the rule table: {unknown}")
    return {key: ROWS_BY_KEY[key].languages for key in keys}


# [L2] One `NAME: language key old -> new` Line Per Changed Limit; `none` Marks An Absent Limit
def changed_limits(
    name: str, old: Mapping[str, Mapping[str, float]], new: Mapping[str, Mapping[str, float]]
) -> list[str]:
    pairs: set[tuple[str, str]] = set()
    for table in (old, new):
        for language, entries in table.items():
            pairs.update((language, key) for key in entries)
    lines: list[str] = []
    for language, key in sorted(pairs):
        before = old.get(language, {}).get(key)
        after = new.get(language, {}).get(key)
        if before != after:
            lines.append(f"{name}: {language} {key} {_shown(before)} -> {_shown(after)}")
    return lines


# [L3] A Limit As Printed: Its Number, Or `none` When The Limit Is Absent
def _shown(value: float | None) -> str:
    return "none" if value is None else str(value)


# [L2] Save A Limits File As `--write` Does: Sorted Keys, Two-Space Indent, Final Newline
def write_limits(path: Path, limits: Mapping[str, Mapping[str, float]]) -> None:
    path.write_text(json.dumps(limits, indent=2, sort_keys=True) + "\n", encoding="utf-8")
