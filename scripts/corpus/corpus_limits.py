"""Harness part: the taste-rule set and the ceiling and floor files that gate the non-taste rates."""

from __future__ import annotations

import json
from pathlib import Path

TASTE_RULES = frozenset(
    {
        "CANON-01/order",
        "CANON-01/fn-lines",
        "CANON-01/type-lines",
        "CANON-01/fn-target",
        "CANON-01/type-target",
        "CANON-01/file-target",
    }
)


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


# [L2] Rules Whose Measured Rate Fell Below Their Recall Floor; A Rule Absent From Measure Is 0
def under_floor(
    measured: dict[str, dict[str, float]],
    floors: dict[str, dict[str, float]],
    taste: frozenset[str],
) -> list[str]:
    breaches: list[str] = []
    # A floor for a language not measured in this run (pin removed) has nothing to check
    for language, rates in sorted(measured.items()):
        breaches.extend(
            f"{language} {rule_key}: {rates.get(rule_key, 0.0):.2f} < floor {floor:.2f}"
            for rule_key, floor in sorted(floors.get(language, {}).items())
            if rule_key not in taste and rates.get(rule_key, 0.0) < floor
        )
    return breaches


# [L1] Per-Language Ceilings From ceilings.json; A Missing Entry Means The Rule Is Not Gated
def load_ceilings(path: Path) -> dict[str, dict[str, float]]:
    return validate_ceilings(json.loads(path.read_text(encoding="utf-8")))


# [L1] Per-Language Recall Floors From floors.json; A Missing Entry Means No Floor
def load_floors(path: Path) -> dict[str, dict[str, float]]:
    return validate_ceilings(json.loads(path.read_text(encoding="utf-8")), "floors.json")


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
