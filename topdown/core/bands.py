"""Size bands: `{ target, max }` pairs per language, max_arity, and legacy integer keys (pure)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, NamedTuple

BandName = Literal[
    "function_lines", "test_function_lines", "type_lines", "file_lines", "nesting_depth"
]
BAND_NAMES: tuple[str, ...] = (
    "function_lines",
    "test_function_lines",
    "type_lines",
    "file_lines",
    "nesting_depth",
)
LEGACY_IGNORED_NOTICE = "{legacy} ignored: {name} is set."
BAND_HINT = "{name} = {{ target = 60, max = 80 }}"
BAND_NOT_TABLE = "{name} must be a table, e.g. {hint}."
BAND_NEEDS_INTS = "{name} needs integer target and max, e.g. {hint}."
BAND_TARGET_OVER_MAX = "{name}: target ({target}) must be <= max ({limit})."
LEGACY_BANDS: dict[str, str] = {
    "max_function_lines": "function_lines",
    "max_module_code_lines": "file_lines",
    "max_nesting_depth": "nesting_depth",
}
MODULE_FUNCTIONS_KEY = "max_module_functions"
MODULE_FUNCTIONS_NOTICE = (
    "max_module_functions is no longer used (the 15-function module limit was removed); "
    "delete it from topdown.toml."
)
BAND_SOURCE_KEYS: frozenset[str] = frozenset(
    (*BAND_NAMES, *LEGACY_BANDS, "max_arity", MODULE_FUNCTIONS_KEY)
)


class Band(NamedTuple):
    target: int
    max: int


DEFAULT_BANDS: dict[str, Band] = {
    "function_lines": Band(60, 80),
    "test_function_lines": Band(80, 150),
    "type_lines": Band(300, 500),
    "file_lines": Band(400, 800),
    "nesting_depth": Band(2, 3),
}
DEFAULT_LANGUAGE_BANDS: dict[str, dict[str, Band]] = {
    "rust": {"type_lines": Band(400, 700), "file_lines": Band(500, 1000)},
    "zig": {"type_lines": Band(400, 700), "file_lines": Band(500, 1000)},
    "c": {"file_lines": Band(500, 1000)},
    "go": {"file_lines": Band(500, 1000)},
}
DEFAULT_MAX_ARITY: dict[str, int] = {"*": 4, "c": 5}


@dataclass(frozen=True)
class BandConfig:
    base: Mapping[str, Band]
    per_language: Mapping[str, Mapping[str, Band]]
    max_arity: Mapping[str, int]


class _BandError(ValueError):
    """A band entry that cannot be used; the message is shown to the user as written."""


# [L0] Effective Band For A Language: Its Own Entry Else The Universal Base
def band_for(bands: BandConfig, name: BandName, language: str) -> Band:
    override = bands.per_language.get(language, {}).get(name)
    return bands.base[name] if override is None else override


# [L0] Arity Limit For A Language: Its Own Entry Else The "*" Default
def arity_limit(bands: BandConfig, language: str) -> int:
    return bands.max_arity.get(language, bands.max_arity["*"])


# [L0] Read Bands From A Thresholds Mapping; Returns (bands, notices, error)
def parse_bands(
    raw_thresholds: Mapping[str, object],
) -> tuple[BandConfig, tuple[str, ...], str | None]:
    base = dict(DEFAULT_BANDS)
    user_languages: dict[str, dict[str, Band]] = {}
    user_arity: dict[str, int] = {}
    notices: list[str] = []
    try:
        _read_entries(raw_thresholds, base=base, per_language=user_languages, max_arity=user_arity)
        _apply_legacy(raw_thresholds, base, notices)
    except _BandError as exc:
        return default_bands(), (), str(exc)
    per_language = _merge_defaults(raw_thresholds, user_languages)
    max_arity = dict(DEFAULT_MAX_ARITY)
    if "max_arity" in raw_thresholds:
        max_arity = {"*": user_arity.get("*", DEFAULT_MAX_ARITY["*"])}
    max_arity.update({lang: limit for lang, limit in user_arity.items() if lang != "*"})
    return BandConfig(base, per_language, max_arity), tuple(notices), None


# [L1] Built-In Language Bands Minus Any Band The User Set Universally, Then User Language Tables
def _merge_defaults(
    raw: Mapping[str, object], user_languages: dict[str, dict[str, Band]]
) -> dict[str, dict[str, Band]]:
    universal = _universal_bands(raw)
    merged: dict[str, dict[str, Band]] = {}
    for lang, bands in DEFAULT_LANGUAGE_BANDS.items():
        merged[lang] = {name: band for name, band in bands.items() if name not in universal}
    for lang, bands in user_languages.items():
        merged.setdefault(lang, {}).update(bands)
    return merged


# [L3] Band Names The User Set Universally, By Bare Name Or By Its Legacy Integer Key
def _universal_bands(raw: Mapping[str, object]) -> set[str]:
    universal: set[str] = set()
    for name in BAND_NAMES:
        legacy_key = next((legacy for legacy, target in LEGACY_BANDS.items() if target == name), "")
        if name in raw or legacy_key in raw:
            universal.add(name)
    return universal


# [L0] Built-In Bands: Universal Base, Rust/Zig/C/Go Overrides, And max_arity
def default_bands() -> BandConfig:
    return BandConfig(
        base=dict(DEFAULT_BANDS),
        per_language={lang: dict(bands) for lang, bands in DEFAULT_LANGUAGE_BANDS.items()},
        max_arity=dict(DEFAULT_MAX_ARITY),
    )


# [L1] Band Tables, Language Tables And max_arity From The Raw Mapping
def _read_entries(
    raw: Mapping[str, object],
    *,
    base: dict[str, Band],
    per_language: dict[str, dict[str, Band]],
    max_arity: dict[str, int],
) -> None:
    for key, value in raw.items():
        if key in BAND_NAMES:
            base[key] = _band(key, value)
        elif key == "max_arity":
            max_arity["*"] = _int(key, value)
        elif isinstance(value, dict) and key not in BAND_SOURCE_KEYS:
            _read_language(key, value, per_language=per_language, max_arity=max_arity)


# [L2] One [thresholds.<language>] Table: Band Entries And max_arity For That Language Only
def _read_language(
    language: str,
    table: dict[str, object],
    *,
    per_language: dict[str, dict[str, Band]],
    max_arity: dict[str, int],
) -> None:
    for name, value in table.items():
        if name == "max_arity":
            max_arity[language] = _int(name, value)
        elif name in BAND_NAMES:
            per_language.setdefault(language, {})[name] = _band(name, value)


# [L1] Legacy Integer Keys Map To A Band Unless Its Table Is Set (The Table Wins With A Notice)
def _apply_legacy(raw: Mapping[str, object], base: dict[str, Band], notices: list[str]) -> None:
    for legacy, name in LEGACY_BANDS.items():
        if legacy not in raw:
            continue
        value = _int(legacy, raw[legacy])
        if name in raw:
            notices.append(LEGACY_IGNORED_NOTICE.format(legacy=legacy, name=name))
        else:
            base[name] = legacy_band(legacy, value)
    if MODULE_FUNCTIONS_KEY in raw:
        notices.append(MODULE_FUNCTIONS_NOTICE)


# [L2] Legacy Integer To Band (max_function_lines Target Is 75 Percent Of max, Rounded To 5)
def legacy_band(legacy: str, value: int) -> Band:
    if legacy == "max_function_lines":
        # round(0.75 * value / 5) * 5 in integer math, ties up; never above value
        return Band(min(value, 5 * ((3 * value + 10) // 20)), value)
    if legacy == "max_module_code_lines":
        return Band(value, max(DEFAULT_BANDS["file_lines"].max, value))
    return Band(value, value + 1)


# [L3] A Band Entry Is A { target, max } Table Of Integers With target <= max
def _band(name: str, value: object) -> Band:
    hint = BAND_HINT.format(name=name)
    if not isinstance(value, dict):
        raise _BandError(BAND_NOT_TABLE.format(name=name, hint=hint))
    target, limit = value.get("target"), value.get("max")
    if type(target) is not int or type(limit) is not int:
        raise _BandError(BAND_NEEDS_INTS.format(name=name, hint=hint))
    if target > limit:
        raise _BandError(BAND_TARGET_OVER_MAX.format(name=name, target=target, limit=limit))
    return Band(target, limit)


# [L3] Integer Check For max_arity And The Legacy Keys
def _int(name: str, value: object) -> int:
    if type(value) is not int:
        raise _BandError(f"{name} must be of type int.")
    return value


# [L0] JSON-Ready Snapshot: Base Bands, Per-Language Bands, And max_arity
def band_payload(bands: BandConfig) -> dict[str, object]:
    return {
        "bands": _entries_json(bands.base),
        "per_language": {
            lang: _entries_json(entries) for lang, entries in bands.per_language.items()
        },
        "max_arity": dict(bands.max_arity),
    }


# [L1] One Name-To-Band Mapping As { name: { target, max } }
def _entries_json(entries: Mapping[str, Band]) -> dict[str, dict[str, int]]:
    return {name: {"target": band.target, "max": band.max} for name, band in entries.items()}
