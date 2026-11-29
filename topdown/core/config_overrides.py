"""Path-scoped [[overrides]]: the config one file gets from the entries whose globs match it (pure).

Entries apply after workspace inheritance, in file order, so a later matching entry wins. Globs
match the path relative to the root that wrote the entry (a workspace entry's root is the
workspace root); a file outside the governing root matches none.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from topdown.core.bands import BAND_NAMES, LEGACY_BANDS, Band, BandConfig, parse_bands
from topdown.core.config import (
    OVERRIDE_SCALAR_KEYS,
    PathOverride,
    RuleConfig,
    ThresholdConfig,
    TopdownConfig,
    legacy_mirrors,
)
from topdown.core.rule_levels import RuleValue
from topdown.core.testing_scope import glob_match

WINDOWS_DRIVE = re.compile(r"[A-Za-z]:")


# [L0] Effective Config For One File: Every Matching Entry Applied In File Order
def config_for_path(config: TopdownConfig, rel_posix: str) -> TopdownConfig:
    effective = config
    for entry in matching_overrides(config, rel_posix):
        rules = RuleConfig(_with_rules(effective.rules.overrides, entry.rules))
        thresholds = _with_thresholds(effective.thresholds, entry.thresholds)
        effective = replace(effective, rules=rules, thresholds=thresholds)
    return effective


# [L1] The Entries Whose Globs Match A Root-Relative Path (Nothing Outside The Governing Root)
def matching_overrides(config: TopdownConfig, rel_posix: str) -> tuple[PathOverride, ...]:
    if rel_posix == ".." or rel_posix.startswith(("../", "/")) or WINDOWS_DRIVE.match(rel_posix):
        return ()
    matched: list[PathOverride] = []
    for entry in config.overrides:
        # The path as the entry's own root sees it (a workspace entry reads repo-root paths).
        under_base = f"{entry.base}/{rel_posix}" if entry.base else rel_posix
        if any(glob_match(pattern, under_base) for pattern in entry.globs):
            matched.append(entry)
    return tuple(matched)


# [L2] Entry Levels Replace Earlier Ones; A Bare RULE Also Clears Its RULE/category Children
def _with_rules(
    current: Mapping[str, RuleValue], added: Mapping[str, RuleValue]
) -> Mapping[str, RuleValue]:
    kept: dict[str, RuleValue] = {}
    for key, value in current.items():
        # A newer entry replaces the same rule key, or a child of a bare rule it names.
        replaced = any(key == name or key.startswith(f"{name}/") for name in added)
        if not replaced:
            kept[key] = value
    return MappingProxyType({**kept, **added})


# [L2] Entry Scalars And Bands Replace The Effective Ones (A Band Replaces Every Language's Entry)
def _with_thresholds(thresholds: ThresholdConfig, table: Mapping[str, object]) -> ThresholdConfig:
    if not table:
        return thresholds
    bands = _with_bands(thresholds.bands, table)
    scalars = {name: table[name] for name in OVERRIDE_SCALAR_KEYS if name in table}
    return replace(thresholds, **scalars, bands=bands, **legacy_mirrors(bands))


# [L3] Entry Bands Replace The Universal Band For Every Language (Per-Language Entries Dropped)
def _with_bands(bands: BandConfig, table: Mapping[str, object]) -> BandConfig:
    named = {name for name in BAND_NAMES if name in table}
    named |= {band for legacy, band in LEGACY_BANDS.items() if legacy in table}
    if not named:
        return bands
    chosen, _notices, _error = parse_bands(table)
    base = {**bands.base, **{name: chosen.base[name] for name in named}}
    per_language: dict[str, dict[str, Band]] = {}
    for language, entries in bands.per_language.items():
        kept_entries = {name: band for name, band in entries.items() if name not in named}
        if kept_entries:
            per_language[language] = kept_entries
    return replace(bands, base=base, per_language=per_language)
