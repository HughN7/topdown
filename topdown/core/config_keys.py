"""Every key a topdown.toml table may hold, derived from the parser's own tables (pure).

Nothing here lists a setting by hand: the key sets come from the config dataclasses and the
parser's constants, so a new setting is known the moment the parser knows it.
"""

from __future__ import annotations

from dataclasses import fields

from topdown.core.bands import BAND_NAMES, BAND_SOURCE_KEYS, DEFAULT_LANGUAGE_BANDS
from topdown.core.config import (
    ARITY_LIST_KEYS,
    OVERRIDE_KEYS,
    OVERRIDE_THRESHOLD_KEYS,
    RETIRED_THRESHOLD_KEYS,
    THRESHOLD_TYPES,
    BoundaryConfig,
    PathsConfig,
    ThresholdConfig,
    TopdownConfig,
)
from topdown.core.config_forbid import FORBID_KEYS
from topdown.core.config_merge import EXTEND_PREFIX, WORKSPACE_KEY
from topdown.core.hook_config import HookConfig
from topdown.core.lang_adapters import ADAPTERS

NOT_FILE_KEYS = frozenset({"root_posix", "notices", "bands"})
WORKSPACE_KEYS = frozenset({"inherit"})
LANGUAGE_TABLE_KEYS = frozenset({*BAND_NAMES, "max_arity"})
LANGUAGE_NAMES = frozenset({*ADAPTERS, *DEFAULT_LANGUAGE_BANDS})


# The Keys Each Table Accepts, Keyed By Table Name ("" Is The Top Level)
def allowed_keys() -> dict[str, frozenset[str]]:
    thresholds = (
        _field_keys(ThresholdConfig)
        | BAND_SOURCE_KEYS
        | frozenset(THRESHOLD_TYPES)
        | RETIRED_THRESHOLD_KEYS
    )
    boundaries = _field_keys(BoundaryConfig)
    paths = _field_keys(PathsConfig)
    # Why: the parser also reads every one of these at the top level (legacy spelling).
    top = _field_keys(TopdownConfig) | {WORKSPACE_KEY, "complexity_mode"}
    top = top | thresholds | boundaries | paths | frozenset(ARITY_LIST_KEYS)
    return {
        "": _with_extensions(top),
        "thresholds": _with_extensions(thresholds | LANGUAGE_NAMES),
        "boundaries": _with_extensions(boundaries),
        "paths": _with_extensions(paths),
        "hook": _field_keys(HookConfig),
        WORKSPACE_KEY: WORKSPACE_KEYS,
        "language": LANGUAGE_TABLE_KEYS,
        "overrides": OVERRIDE_KEYS,
        "overrides.thresholds": OVERRIDE_THRESHOLD_KEYS | RETIRED_THRESHOLD_KEYS,
        "forbid": FORBID_KEYS,
    }


# Each Key Plus Its `extend_<key>` Spelling (Workspace Inheritance Appends To A List)
def _with_extensions(names: frozenset[str]) -> frozenset[str]:
    return names | frozenset(f"{EXTEND_PREFIX}{name}" for name in names)


# The Field Names Of A Config Dataclass That A topdown.toml Table Can Spell
def _field_keys(kind: type) -> frozenset[str]:
    return frozenset(item.name for item in fields(kind)) - NOT_FILE_KEYS
