"""Rule levels for [rules]: validate values as written, resolve the effective level (pure)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

from topdown.core.rule_table import Level, default_level

RuleValue = bool | Level | Literal["default"]
LEVEL_BY_WORD: Mapping[str, Level] = MappingProxyType(
    {"block": "block", "warn": "warn", "off": "off"}
)
VALUE_WORDS: frozenset[str] = frozenset({"block", "warn", "off", "default"})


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


# [L0] Effective Level Of A Rule Key: explicit RULE/category, then explicit RULE, then table default
def rule_level(rule: str, category: str | None, overrides: Mapping[str, RuleValue]) -> Level:
    key = f"{rule}/{category}" if category else rule
    for candidate in (key, rule):
        if candidate in overrides:
            return _resolve(overrides[candidate], key)
    return default_level(key)


# [L2] True For A Boolean Or One Of block/warn/off/default
def _is_valid_value(value: object) -> bool:
    return isinstance(value, bool) or (isinstance(value, str) and value in VALUE_WORDS)


# [L2] Turn One Stored Value Into A Level (true: table default, false: off, words: themselves)
def _resolve(value: RuleValue, key: str) -> Level:
    if isinstance(value, bool):
        return default_level(key) if value else "off"
    if value == "default":
        return default_level(key)
    return LEVEL_BY_WORD[value]
