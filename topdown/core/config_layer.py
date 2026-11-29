"""One topdown.toml layer in canonical spelling, so a package key beats the workspace's (pure).

Legacy integers (`max_function_lines`, `max_module_code_lines`, `max_nesting_depth`) become their
band tables and `complexity_mode` becomes a `CANON-05/complexity` rule level, in the layer that
wrote them. Without that, two spellings of one setting survive a merge and the parser picks the
workspace's. A layer that already writes both spellings keeps them, as it does when read alone.
"""

from __future__ import annotations

from collections.abc import Mapping

from topdown.core.bands import LEGACY_BANDS, legacy_band

COMPLEXITY_KEY = "CANON-05/complexity"
COMPLEXITY_MODE_LEVELS: dict[str, str] = {"error": "block", "advisory": "warn", "off": "off"}
MODE_KEY = "complexity_mode"


# [L0] A Layer With Legacy Band Integers And complexity_mode Rewritten To Their Canonical Keys
def canonical_layer(raw: Mapping[str, object]) -> dict[str, object]:
    layer = dict(raw)
    table = layer.get("thresholds")
    thresholds = dict(table) if isinstance(table, dict) else {}
    for legacy, band_name in LEGACY_BANDS.items():
        _move_legacy_band(layer, thresholds, legacy, band_name)
    if thresholds or isinstance(table, dict):
        layer["thresholds"] = thresholds
    _add_complexity_rule(layer)
    return layer


# [L1] Replace One Legacy Integer By Its Band Table Unless The Layer Already Sets That Band
def _move_legacy_band(
    layer: dict[str, object], thresholds: dict[str, object], legacy: str, band_name: str
) -> None:
    holder = thresholds if legacy in thresholds else layer
    value = holder.get(legacy)
    if type(value) is not int or band_name in thresholds or band_name in layer:
        return
    band = legacy_band(legacy, value)
    thresholds[band_name] = {"target": band.target, "max": band.max}
    del holder[legacy]


# [L1] complexity_mode Also Written As An Explicit CANON-05/complexity Level (Layer Rules Win)
def _add_complexity_rule(layer: dict[str, object]) -> None:
    table = layer.get("thresholds")
    mode = layer.get(MODE_KEY, table.get(MODE_KEY) if isinstance(table, dict) else None)
    level = COMPLEXITY_MODE_LEVELS.get(mode) if isinstance(mode, str) else None
    rules = layer.get("rules")
    if level is None or not (rules is None or isinstance(rules, dict)):
        return
    named = dict(rules or {})
    if "CANON-05" in named or COMPLEXITY_KEY in named:
        return
    layer["rules"] = {**named, COMPLEXITY_KEY: level}
