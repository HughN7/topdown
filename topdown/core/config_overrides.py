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

from topdown.core.bands import BAND_NAMES, LEGACY_BANDS, BandConfig, parse_bands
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
        effective = _apply(effective, entry)
    return effective


# [L1] The Entries Whose Globs Match A Root-Relative Path (Nothing Outside The Governing Root)
def matching_overrides(config: TopdownConfig, rel_posix: str) -> tuple[PathOverride, ...]:
    if rel_posix == ".." or rel_posix.startswith(("../", "/")) or WINDOWS_DRIVE.match(rel_posix):
        return ()
    return tuple(
        entry
        for entry in config.overrides
        if any(glob_match(pattern, _under_base(entry, rel_posix)) for pattern in entry.globs)
    )


# [L2] The Path As The Entry's Own Root Sees It (A Workspace Entry Reads Repo-Root Paths)
def _under_base(entry: PathOverride, rel_posix: str) -> str:
    return f"{entry.base}/{rel_posix}" if entry.base else rel_posix


# [L1] One Entry Applied On Top Of An Effective Config (Rules, Then Thresholds)
def _apply(config: TopdownConfig, entry: PathOverride) -> TopdownConfig:
    rules = RuleConfig(_with_rules(config.rules.overrides, entry.rules))
    thresholds = _with_thresholds(config.thresholds, entry.thresholds)
    return replace(config, rules=rules, thresholds=thresholds)


# [L2] Entry Levels Replace Earlier Ones; A Bare RULE Also Clears Its RULE/category Children
def _with_rules(
    current: Mapping[str, RuleValue], added: Mapping[str, RuleValue]
) -> Mapping[str, RuleValue]:
    kept = {key: value for key, value in current.items() if not _replaced(key, added)}
    return MappingProxyType({**kept, **added})


# [L3] True When A Newer Entry Replaces An Earlier Rule Key (Same Key, Or Child Of A Bare Rule)
def _replaced(key: str, added: Mapping[str, RuleValue]) -> bool:
    return any(key == name or key.startswith(f"{name}/") for name in added)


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
    per_language = {
        language: {name: band for name, band in entries.items() if name not in named}
        for language, entries in bands.per_language.items()
    }
    kept = {language: entries for language, entries in per_language.items() if entries}
    return replace(bands, base=base, per_language=kept)
