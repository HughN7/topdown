"""Rule levels for [rules]: validate values as written, resolve the effective level (pure)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from types import MappingProxyType
from typing import Literal

from topdown.core.models import RuleSpec, Violation
from topdown.core.rule_table import ROWS_BY_KEY, Level, default_level

RuleValue = bool | Level | Literal["default"]
LEVEL_BY_WORD: Mapping[str, Level] = MappingProxyType(
    {"block": "block", "warn": "warn", "off": "off"}
)


# [L1] Validate [rules] Values And Keep Each As Written (bool, or block/warn/off/default)
def parse_rule_levels(
    raw_rules: object, known_keys: frozenset[str]
) -> tuple[Mapping[str, RuleValue], str | None]:
    if raw_rules is None:
        return MappingProxyType({}), None
    if not isinstance(raw_rules, dict):
        return MappingProxyType({}), "[rules] must be a table."
    for name, value in raw_rules.items():
        if name not in known_keys:
            return MappingProxyType({}), f"Unknown rule or category '{name}' in [rules]."
        if not _is_valid_value(value):
            return MappingProxyType({}), (
                f'[rules] value for \'{name}\' must be "block", "warn", "off" or a boolean.'
            )
    return MappingProxyType(dict(raw_rules)), None


# [L0] Set Each Finding's Level From [rules] And Drop Findings Whose Rule Is off
def apply_levels(
    violations: Sequence[Violation], overrides: Mapping[str, RuleValue]
) -> tuple[Violation, ...]:
    kept: list[Violation] = []
    for entry in violations:
        level = rule_level(entry.rule, entry.category, overrides)
        if level == "block" and _demoted(entry, overrides):
            level = "warn"
        if level != "off":
            kept.append(replace(entry, level=level))
    return tuple(kept)


# [L0] Promote Every warn Finding To block Unless Its Table Row Is Not promotable (--strict)
def promote_strict(violations: Sequence[Violation]) -> tuple[Violation, ...]:
    promoted: list[Violation] = []
    for entry in violations:
        row = ROWS_BY_KEY.get(RuleSpec(entry.rule, entry.category).key)
        promotable = row is None or row.promotable
        if entry.level == "warn" and promotable:
            promoted.append(replace(entry, level="block"))
        else:
            promoted.append(entry)
    return tuple(promoted)


# [L0] True When Any Finding Is block (only block findings change an exit code)
def has_blocking(violations: Sequence[Violation]) -> bool:
    return any(entry.level == "block" for entry in violations)


# [L1] Effective Level Of A Rule Key: explicit RULE/category, then explicit RULE, then table default
def rule_level(rule: str, category: str | None, overrides: Mapping[str, RuleValue]) -> Level:
    key = f"{rule}/{category}" if category else rule
    for candidate in (key, rule):
        if candidate in overrides:
            return _resolve(overrides[candidate], key)
    return default_level(key)


# [L1] Language Defaults Under The User's [rules]: A Default Yields To An Explicit RULE Or RULE/category
def with_language_defaults(
    language_defaults: Mapping[str, Level], overrides: Mapping[str, RuleValue]
) -> Mapping[str, RuleValue]:
    if not language_defaults:
        return overrides
    merged: dict[str, RuleValue] = {
        key: level
        for key, level in language_defaults.items()
        if key not in overrides and key.split("/", 1)[0] not in overrides
    }
    merged.update(overrides)
    return MappingProxyType(merged)


# [L2] True For A Boolean Or One Of block/warn/off/default
def _is_valid_value(value: object) -> bool:
    if isinstance(value, bool):
        return True
    return isinstance(value, str) and (value == "default" or value in LEVEL_BY_WORD)


# [L2] Turn One Stored Value Into A Level (true: table default, false: off, words: themselves)
def _resolve(value: RuleValue, key: str) -> Level:
    if isinstance(value, bool):
        return default_level(key) if value else "off"
    if value == "default":
        return default_level(key)
    return LEVEL_BY_WORD[value]


# [L2] Review-Candidate Finding Of A Demoting Row (escape-bag, arity) Without An Explicit Override
def _demoted(entry: Violation, overrides: Mapping[str, RuleValue]) -> bool:
    key = RuleSpec(entry.rule, entry.category).key
    row = ROWS_BY_KEY.get(key)
    if entry.confidence != "review-candidate" or row is None:
        return False
    if not row.demote_review_candidates:
        return False
    return key not in overrides and entry.rule not in overrides
