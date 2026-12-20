"""Default-ON rule/threshold/boundary configuration (pure TOML string transforms only)."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import NamedTuple

from topdown.core.bands import (
    BAND_NAMES,
    BAND_SOURCE_KEYS,
    LEGACY_BANDS,
    BandConfig,
    default_bands,
    parse_bands,
)
from topdown.core.config_baseline import parse_baseline
from topdown.core.config_forbid import ForbidEdge, layers_error, parse_forbid
from topdown.core.config_guard import (
    Expectation,
    guard_reason,
    refusal_line,
    retired_reset_reason,
)
from topdown.core.config_layer import COMPLEXITY_KEY, COMPLEXITY_MODE_LEVELS
from topdown.core.config_merge import merge_raw
from topdown.core.config_order import (
    DEFAULT_ORDER,
    OrderDirection,
    override_order_error,
    parse_order,
)
from topdown.core.hook_config import HookConfig, parse_hook_config
from topdown.core.models import VALID_RULE_CATEGORIES, VALID_RULE_IDS
from topdown.core.rule_levels import LEVEL_BY_WORD, RuleValue, parse_rule_levels, rule_level
from topdown.core.rule_table import default_level
from topdown.core.toml_edit import SectionEdit, rewrite_section, strip_retired_key_text

KNOWN_RULE_KEYS: frozenset[str] = VALID_RULE_IDS | VALID_RULE_CATEGORIES
RETIRED_THRESHOLD_KEYS = frozenset({"require_tier_tags"})
RETIRED_TIER_TAGS_ERROR = (
    "`require_tier_tags` was removed: missing tags and [L1]-[L3] are no longer checked "
    "(use optional `[entry]`). Delete the line (or run `topdown config reset require_tier_tags`)."
)
OVERRIDE_KEYS = frozenset({"paths", "rules", "thresholds"})
INVALID_CONFIG_MESSAGE = "Invalid topdown.toml: {error}"
OVERRIDE_PATHS_MESSAGE = '{label} needs a non-empty "paths" list of strings.'
NOT_A_STRING_LIST_MESSAGE = "{name} must be a list of strings."
# Thresholds a [[overrides]] entry may set: scalars, then size bands (or their legacy integers).
OVERRIDE_SCALAR_KEYS = ("max_complexity", "allow_loop_index_names")
OVERRIDE_THRESHOLD_KEYS = frozenset({*OVERRIDE_SCALAR_KEYS, *BAND_NAMES, *LEGACY_BANDS})
COMPLEXITY_MODES = ("advisory", "error", "off")
THRESHOLD_TYPES: dict[str, type] = {
    "allow_loop_index_names": bool,
    "max_function_lines": int,
    "max_nesting_depth": int,
    "max_complexity": int,
    "complexity_mode": str,
}
THRESHOLD_DEFAULTS: dict[str, bool | int | str] = {
    "allow_loop_index_names": False,
    "max_function_lines": 80,
    "max_nesting_depth": 2,
    "max_complexity": 15,
    "complexity_mode": "advisory",
}
BOUNDARY_LIST_KEYS = ("pure_dirs", "shell_dirs", "extra_io_imports", "layers")
BOUNDARY_BOOL_KEYS = ("exhaustive_dirs", "use_default_io_imports")
ARITY_LIST_KEYS = ("arity_exempt_decorators", "ambient_params")
SETTING_SECTIONS: dict[str, str] = {
    **{key: "thresholds" for key in THRESHOLD_TYPES},
    **{key: "boundaries" for key in BOUNDARY_LIST_KEYS + BOUNDARY_BOOL_KEYS},
}


class _Plan(NamedTuple):
    """One edit: the section rewrite and the only change the file may show afterwards."""

    edit: SectionEdit
    expectation: Expectation


@dataclass(frozen=True)
class RuleConfig:
    overrides: Mapping[str, RuleValue] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class ThresholdConfig:
    allow_loop_index_names: bool = False
    max_function_lines: int = 80
    max_nesting_depth: int = 2
    max_complexity: int = 15
    complexity_mode: str = "advisory"
    bands: BandConfig = field(default_factory=default_bands)
    # None keeps the language adapter's list; a [thresholds] list replaces it.
    arity_exempt_decorators: tuple[str, ...] | None = None
    ambient_params: tuple[str, ...] | None = None


@dataclass(frozen=True)
class BoundaryConfig:
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    extra_io_imports: tuple[str, ...] = ()
    use_default_io_imports: bool = True
    exhaustive_dirs: bool = False
    # Opt-in CANON-02/layer-import: top layer first (a folder may import only layers after it),
    # plus explicit forbidden edges. Both empty means the rule does nothing.
    layers: tuple[str, ...] = ()
    forbid: tuple[ForbidEdge, ...] = ()


@dataclass(frozen=True)
class PathsConfig:
    test_globs: tuple[str, ...] = ()
    not_test_globs: tuple[str, ...] = ()


class PathOverride(NamedTuple):
    """One validated [[overrides]] entry: the globs it applies to, and what it sets."""

    globs: tuple[str, ...]
    rules: Mapping[str, RuleValue]
    thresholds: Mapping[str, object]
    # Package root relative to the root the entry was written under (empty for the package's own)
    base: str = ""


@dataclass(frozen=True)
class TopdownConfig:
    root_posix: str = ""
    rules: RuleConfig = field(default_factory=RuleConfig)
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)
    boundaries: BoundaryConfig = field(default_factory=BoundaryConfig)
    exclude_dirs: tuple[str, ...] = ()
    paths: PathsConfig = field(default_factory=PathsConfig)
    notices: tuple[str, ...] = ()
    hook: HookConfig = field(default_factory=HookConfig)
    overrides: tuple[PathOverride, ...] = ()
    order: OrderDirection = DEFAULT_ORDER
    baseline: str | None = None


# Parse topdown.toml Text Into Effective Config (A [workspace] Root Mapping Is Merged Under
# It)
def load_config_from_toml(
    toml_text: str | None,
    root_posix: str,
    workspace: Mapping[str, object] | None = None,
    workspace_base: str = "",
) -> tuple[TopdownConfig, str | None]:
    base = TopdownConfig(root_posix=root_posix)
    if toml_text is None:
        return base, None
    try:
        raw = tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError as exc:
        return base, INVALID_CONFIG_MESSAGE.format(error=exc)
    order, order_error = parse_order(raw)
    if order_error is not None:
        return base, INVALID_CONFIG_MESSAGE.format(error=order_error)
    baseline, baseline_error = parse_baseline(raw)
    if baseline_error is not None:
        return base, INVALID_CONFIG_MESSAGE.format(error=baseline_error)
    inherited, err = _parse_overrides(workspace or {})
    if err is not None:
        return base, INVALID_CONFIG_MESSAGE.format(error=err)
    if workspace is not None:
        own_overrides = raw.get("overrides", [])
        raw = merge_raw(_without_overrides(workspace), _without_overrides(raw))
        raw["overrides"] = own_overrides
    list_error = _list_setting_error(raw)
    if list_error is not None:
        return base, INVALID_CONFIG_MESSAGE.format(error=list_error)
    rule_overrides, err = parse_rule_levels(_with_complexity_mapping(raw), KNOWN_RULE_KEYS)
    rules = RuleConfig(rule_overrides) if err is None else RuleConfig()
    thresholds, notices, err = _parse_thresholds(raw) if err is None else (base.thresholds, (), err)
    boundaries, err = _parse_boundaries(raw) if err is None else (base.boundaries, err)
    hook, err = parse_hook_config(raw.get("hook")) if err is None else (base.hook, err)
    overrides, err = _parse_overrides(raw) if err is None else ((), err)
    tagged = (entry._replace(base=workspace_base) for entry in inherited)
    overrides = (*tagged, *overrides)
    if err is not None:
        return base, INVALID_CONFIG_MESSAGE.format(error=err)
    excludes = _str_list(_pick(raw, "exclude_dirs", ()))
    paths = PathsConfig(
        test_globs=tuple(_str_list(_pick(raw, "test_globs", ()))),
        not_test_globs=tuple(_str_list(_pick(raw, "not_test_globs", ()))),
    )
    cfg = TopdownConfig(
        root_posix,
        rules,
        thresholds,
        boundaries,
        tuple(map(_norm_dir, excludes)),
        paths,
        notices,
        hook,
        overrides,
        order=order,
        baseline=baseline,
    )
    return cfg, None


# Copy Of A Topdown Mapping Without Its [[overrides]] (They Append Across Layers)
def _without_overrides(raw: Mapping[str, object]) -> dict[str, object]:
    return {name: value for name, value in raw.items() if name != "overrides"}


# Cascade Resolution (explicit RULE/category beats RULE; default level, off disables)
def is_rule_enabled(rule: str, category: str | None, cfg: TopdownConfig) -> bool:
    return rule_level(rule, category, cfg.rules.overrides) != "off"


# Deterministic Edit Of topdown.toml Text (disable|enable|reset|set); The Result Differs
# From
# The Input By Exactly The Requested Key, Or The Edit Is Refused
def mutate_rule_config(
    toml_text: str, *, action: str, key: str, value: str | None = None
) -> tuple[str | None, str | None]:
    try:
        parsed = tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError as exc:
        return None, INVALID_CONFIG_MESSAGE.format(error=exc)
    if key in RETIRED_THRESHOLD_KEYS:
        return _mutate_retired_key(toml_text, parsed, action=action, key=key)
    planned = _plan_edit(action, key, value)
    if isinstance(planned, str):
        return None, planned
    updated, error = rewrite_section(toml_text, planned.edit)
    if updated is None:
        return None, error or refusal_line(key, "the edit failed")
    reason = guard_reason(toml_text, updated, planned.expectation)
    if reason is not None:
        return None, refusal_line(key, reason)
    return updated, None


# Set Is Refused And Reset Drops A Retired Threshold Key Everywhere It Appears
def _mutate_retired_key(
    toml_text: str, parsed: Mapping[str, object], *, action: str, key: str
) -> tuple[str | None, str | None]:
    if action == "set":
        return None, RETIRED_TIER_TAGS_ERROR
    if action in ("enable", "disable"):
        return None, f"Unknown rule or category '{key}'."
    if action != "reset":
        return None, f"Unknown config action '{action}'."
    updated, error = strip_retired_key_text(toml_text, parsed, key=key)
    if updated is None:
        return None, error or refusal_line(key, "the edit failed")
    reason = retired_reset_reason(parsed, updated, key=key)
    return (None, refusal_line(key, reason)) if reason is not None else (updated, None)


# The Section Edit For An Action And What That Edit Is Allowed To Change (Or Why It Is Unknown)
def _plan_edit(action: str, key: str, value: str | None) -> _Plan | str:
    if action == "set":
        return _plan_setting(key, value)
    if action not in ("disable", "enable", "reset"):
        return f"Unknown config action '{action}'."
    if key not in KNOWN_RULE_KEYS:
        return f"Unknown rule or category '{key}'."
    drop = {key} | {known for known in KNOWN_RULE_KEYS if known.startswith(f"{key}/")}
    if action == "enable":
        drop = {key}
    if action == "reset":
        return _Plan(
            SectionEdit("rules", frozenset(drop), ()), Expectation("rules", frozenset(drop), ())
        )
    enabled = action == "enable"
    edit = SectionEdit("rules", frozenset(drop), (f'"{key}" = {"true" if enabled else "false"}',))
    return _Plan(edit, Expectation("rules", frozenset(drop), ((key, enabled),)))


# Legacy complexity_mode Becomes CANON-05/complexity Unless [rules] Already Names CANON-05
def _with_complexity_mapping(raw: dict[str, object]) -> object:
    rules = raw.get("rules")
    mode = _pick(raw, "complexity_mode", None)
    level = COMPLEXITY_MODE_LEVELS.get(mode) if isinstance(mode, str) else None
    if level in (None, default_level(COMPLEXITY_KEY)) or not (
        rules is None or isinstance(rules, dict)
    ):
        return rules
    named = dict(rules or {})
    if "CANON-05" in named or COMPLEXITY_KEY in named:
        return rules
    return {**named, COMPLEXITY_KEY: level}


# Merge Defaults With [thresholds] And Legacy Top-Level Keys; Bands Set The Legacy Mirrors
def _parse_thresholds(
    raw: dict[str, object],
) -> tuple[ThresholdConfig, tuple[str, ...], str | None]:
    merged: dict[str, bool | int | str] = dict(THRESHOLD_DEFAULTS)
    for name, expected in THRESHOLD_TYPES.items():
        found = _pick(raw, name, None)
        if found is None:
            continue
        if type(found) is not expected:
            return ThresholdConfig(), (), f"{name} must be of type {expected.__name__}."
        merged[name] = found
    if merged["complexity_mode"] not in COMPLEXITY_MODES:
        return ThresholdConfig(), (), f"complexity_mode must be one of {COMPLEXITY_MODES}."
    table = raw.get("thresholds")
    source: dict[str, object] = {
        key: value for key, value in raw.items() if key in BAND_SOURCE_KEYS
    }
    source |= table if isinstance(table, dict) else {}
    bands, notices, err = parse_bands(source)
    if err is not None:
        return ThresholdConfig(), (), err
    mirrors = legacy_mirrors(bands)
    lists = _arity_lists(raw)
    return replace(ThresholdConfig(), **{**merged, **mirrors}, bands=bands, **lists), notices, None


# Optional [thresholds] Arity Lists: Unset Keeps The Adapter Default, A List Replaces It
def _arity_lists(raw: dict[str, object]) -> dict[str, tuple[str, ...] | None]:
    lists: dict[str, tuple[str, ...] | None] = {}
    for name in ARITY_LIST_KEYS:
        found = _pick(raw, name, None)
        lists[name] = None if found is None else tuple(_str_list(found))
    return lists


# Legacy Mirrors From Bands (function_lines max, nesting_depth target)
def legacy_mirrors(bands: BandConfig) -> dict[str, int]:
    return {
        "max_function_lines": bands.base["function_lines"].max,
        "max_nesting_depth": bands.base["nesting_depth"].target,
    }


# Read [boundaries]; exhaustive_dirs defaults ON once dirs are declared
def _parse_boundaries(raw: dict[str, object]) -> tuple[BoundaryConfig, str | None]:
    lists = {name: tuple(_str_list(_pick(raw, name, ()))) for name in BOUNDARY_LIST_KEYS}
    pure = tuple(map(_norm_dir, lists["pure_dirs"]))
    shell = tuple(map(_norm_dir, lists["shell_dirs"]))
    flags: dict[str, bool] = {}
    for name in BOUNDARY_BOOL_KEYS:
        found = _pick(raw, name, None)
        if found is not None and not isinstance(found, bool):
            return BoundaryConfig(), f"{name} must be a boolean."
        flags[name] = found if isinstance(found, bool) else name == "use_default_io_imports"
        if name == "exhaustive_dirs" and found is None:
            flags[name] = bool(pure or shell)
    layers = tuple(map(_norm_dir, lists["layers"]))
    forbid, forbid_error = parse_forbid(raw)
    error = forbid_error or layers_error(layers)
    if error is not None:
        return BoundaryConfig(), error
    extra = lists["extra_io_imports"]
    return BoundaryConfig(pure, shell, extra, layers=layers, forbid=forbid, **flags), None


# Every [[overrides]] Entry In File Order; The First Invalid Entry Is Reported
def _parse_overrides(raw: Mapping[str, object]) -> tuple[tuple[PathOverride, ...], str | None]:
    entries = raw.get("overrides", [])
    if not (isinstance(entries, list) and all(isinstance(entry, dict) for entry in entries)):
        return (), "overrides must be an array of tables ([[overrides]])."
    found: list[PathOverride] = []
    for position, entry in enumerate(entries, start=1):
        override, error = _parse_override(entry, position)
        if error is not None:
            return (), error
        if override is not None:
            found.append(override)
    return tuple(found), None


# One [[overrides]] Entry: Its paths Globs, [rules] Levels And Allowed [thresholds]
def _parse_override(
    entry: dict[str, object], position: int
) -> tuple[PathOverride | None, str | None]:
    label = f"[[overrides]] entry {position}"
    order_error = override_order_error(entry)
    if order_error is not None:
        return None, f"{label}: {order_error}"
    unknown = sorted(set(entry) - OVERRIDE_KEYS)
    if unknown:
        return None, f"{label} has unknown key '{unknown[0]}' (allowed: paths, rules, thresholds)."
    globs = entry.get("paths")
    if not (isinstance(globs, list) and globs and all(isinstance(item, str) for item in globs)):
        return None, OVERRIDE_PATHS_MESSAGE.format(label=label)
    rules, rule_error = parse_rule_levels(entry.get("rules"), KNOWN_RULE_KEYS)
    if rule_error is not None:
        return None, f"{label}: {rule_error}"
    table = entry.get("thresholds", {})
    if not isinstance(table, dict):
        return None, f"{label}: thresholds must be a table."
    threshold_error = _override_threshold_error(table)
    if threshold_error is not None:
        return None, f"{label}: {threshold_error}"
    cleaned = {name: value for name, value in table.items() if name not in RETIRED_THRESHOLD_KEYS}
    return PathOverride(tuple(globs), rules, cleaned), None


# Why An Override's thresholds Table Cannot Apply (Keys, Scalar Types, Band Shapes), Or None
def _override_threshold_error(table: Mapping[str, object]) -> str | None:
    cleaned = {name: value for name, value in table.items() if name not in RETIRED_THRESHOLD_KEYS}
    refused = sorted(set(cleaned) - OVERRIDE_THRESHOLD_KEYS)
    if refused:
        return f"thresholds.{refused[0]} cannot be set per path."
    for name in OVERRIDE_SCALAR_KEYS:
        if name in cleaned and type(cleaned[name]) is not THRESHOLD_TYPES[name]:
            return f"{name} must be of type {THRESHOLD_TYPES[name].__name__}."
    _bands, _notices, error = parse_bands(cleaned)
    return error


# Plan `topdown config set <key> <value>`
def _plan_setting(key: str, value: str | None) -> _Plan | str:
    if key in KNOWN_RULE_KEYS and value is not None:
        return _plan_rule_level(key, value)
    section = SETTING_SECTIONS.get(key)
    if section is None or value is None:
        return f"Unknown or valueless setting '{key}'."
    literal, err = _coerce_value(key, value)
    if literal is None:
        return err or f"Invalid value '{value}' for {key}."
    edit = SectionEdit(section, frozenset({key}), (f"{key} = {literal}",))
    return _Plan(edit, Expectation(section, frozenset({key}), ((key, json.loads(literal)),)))


# Plan A Level In [rules]; A Bare RULE Also Clears Its RULE/* Children
def _plan_rule_level(key: str, value: str) -> _Plan | str:
    if value not in LEVEL_BY_WORD:
        return f"Invalid level '{value}' for {key} (expected block, warn or off)."
    children = {known for known in KNOWN_RULE_KEYS if known.startswith(f"{key}/")}
    drop = frozenset({key, *children})
    edit = SectionEdit("rules", drop, (f'"{key}" = "{value}"',))
    return _Plan(edit, Expectation("rules", drop, ((key, value),)))


# Coerce CLI String Into A TOML Literal Using The Setting's Declared Type
def _coerce_value(key: str, value: str) -> tuple[str | None, str | None]:
    if key in BOUNDARY_LIST_KEYS:
        items = [item.strip() for item in value.split(",") if item.strip()]
        return json.dumps(items), None
    expected = THRESHOLD_TYPES.get(key, bool)
    if expected is bool and value.lower() in ("true", "false"):
        return value.lower(), None
    if expected is int and value.isdigit():
        return value, None
    if expected is str and value in COMPLEXITY_MODES:
        return json.dumps(value), None
    return None, f"Invalid value '{value}' for {key} (expected {expected.__name__})."


# Error For The First List-Valued Setting Given As Anything But A List Of Strings
def _list_setting_error(raw: dict[str, object]) -> str | None:
    for name in (
        *BOUNDARY_LIST_KEYS,
        "exclude_dirs",
        "test_globs",
        "not_test_globs",
        *ARITY_LIST_KEYS,
    ):
        found = _pick(raw, name, None)
        if found is not None and not (
            isinstance(found, list) and all(isinstance(item, str) for item in found)
        ):
            return NOT_A_STRING_LIST_MESSAGE.format(name=name)
    return None


# Look Up A Key In [thresholds], [boundaries], [paths], then top level (legacy)
def _pick(raw: dict[str, object], name: str, default: object) -> object:
    for table_name in ("thresholds", "boundaries", "paths"):
        table = raw.get(table_name)
        if isinstance(table, dict) and name in table:
            return table[name]
    return raw.get(name, default)


# Keep Only String Entries From A TOML Array
def _str_list(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


# Normalize Directory Prefix To Bare Posix Form
def _norm_dir(entry: str) -> str:
    return entry.replace("\\", "/").strip().strip("/").removeprefix("./")
