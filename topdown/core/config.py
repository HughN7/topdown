"""Default-ON rule/threshold/boundary configuration (pure TOML string transforms only)."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field

from topdown.core.models import VALID_RULE_CATEGORIES, VALID_RULE_IDS

KNOWN_RULE_KEYS: frozenset[str] = VALID_RULE_IDS | VALID_RULE_CATEGORIES
COMPLEXITY_MODES = ("advisory", "error", "off")
THRESHOLD_TYPES: dict[str, type] = {
    "require_tier_tags": bool,
    "max_function_lines": int,
    "max_module_code_lines": int,
    "max_module_functions": int,
    "max_nesting_depth": int,
    "max_complexity": int,
    "complexity_mode": str,
}
THRESHOLD_DEFAULTS: dict[str, bool | int | str] = {
    "require_tier_tags": True,
    "max_function_lines": 80,
    "max_module_code_lines": 450,
    "max_module_functions": 15,
    "max_nesting_depth": 2,
    "max_complexity": 10,
    "complexity_mode": "advisory",
}
BOUNDARY_LIST_KEYS = ("pure_dirs", "shell_dirs", "extra_io_imports")
BOUNDARY_BOOL_KEYS = ("exhaustive_dirs", "use_default_io_imports")
SETTING_SECTIONS: dict[str, str] = {
    **{key: "thresholds" for key in THRESHOLD_TYPES},
    **{key: "boundaries" for key in BOUNDARY_LIST_KEYS + BOUNDARY_BOOL_KEYS},
}
SECTION_PATTERN = re.compile(r"^\s*\[+\s*([^\[\]]+?)\s*\]+\s*(?:#.*)?$")
KEY_PATTERN = re.compile(r'^\s*(?:"([^"]+)"|([A-Za-z0-9_./-]+))\s*=')


@dataclass(frozen=True)
class RuleConfig:
    overrides: dict[str, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class ThresholdConfig:
    require_tier_tags: bool = True
    max_function_lines: int = 80
    max_module_code_lines: int = 450
    max_module_functions: int = 15
    max_nesting_depth: int = 2
    max_complexity: int = 10
    complexity_mode: str = "advisory"


@dataclass(frozen=True)
class BoundaryConfig:
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    extra_io_imports: tuple[str, ...] = ()
    use_default_io_imports: bool = True
    exhaustive_dirs: bool = False


@dataclass(frozen=True)
class TopdownConfig:
    root_posix: str = ""
    rules: RuleConfig = field(default_factory=RuleConfig)
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)
    boundaries: BoundaryConfig = field(default_factory=BoundaryConfig)
    exclude_dirs: tuple[str, ...] = ()


# [L0] Parse topdown.toml Text Into Effective Config
def load_config_from_toml(
    toml_text: str | None, root_posix: str
) -> tuple[TopdownConfig, str | None]:
    base = TopdownConfig(root_posix=root_posix)
    if toml_text is None:
        return base, None
    try:
        raw = tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError as exc:
        return base, f"Invalid topdown.toml: {exc}"
    rules, err = _parse_rules(raw.get("rules"))
    thresholds, err = _parse_thresholds(raw) if err is None else (base.thresholds, err)
    boundaries, err = _parse_boundaries(raw) if err is None else (base.boundaries, err)
    if err is not None:
        return base, f"Invalid topdown.toml: {err}"
    excludes = _str_list(_pick(raw, "exclude_dirs", ()))
    cfg = TopdownConfig(root_posix, rules, thresholds, boundaries, tuple(map(_norm_dir, excludes)))
    return cfg, None


# [L0] Cascade Resolution (explicit RULE/category beats RULE; default ON)
def is_rule_enabled(rule: str, category: str | None, cfg: TopdownConfig) -> bool:
    overrides = cfg.rules.overrides
    scoped = f"{rule}/{category}" if category else None
    if scoped is not None and scoped in overrides:
        return overrides[scoped]
    return overrides.get(rule, True)


# [L0] Deterministic Edit Of topdown.toml Text (disable|enable|reset|set)
def mutate_rule_config(
    toml_text: str, *, action: str, key: str, value: str | None = None
) -> tuple[str | None, str | None]:
    try:
        tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError as exc:
        return None, f"Invalid topdown.toml: {exc}"
    if action == "set":
        return _mutate_setting(toml_text, key, value)
    if action not in ("disable", "enable", "reset"):
        return None, f"Unknown config action '{action}'."
    if key not in KNOWN_RULE_KEYS:
        return None, f"Unknown rule or category '{key}'."
    drop = {key} | {known for known in KNOWN_RULE_KEYS if known.startswith(f"{key}/")}
    if action == "enable":
        drop = {key}
    adds = [] if action == "reset" else [f'"{key}" = {"true" if action == "enable" else "false"}']
    return _rewrite_section(toml_text, "rules", drop, adds)


# [L1] Validate And Collect [rules] Overrides
def _parse_rules(raw_rules: object) -> tuple[RuleConfig, str | None]:
    if raw_rules is None:
        return RuleConfig(), None
    if not isinstance(raw_rules, dict):
        return RuleConfig(), "[rules] must be a table."
    for name, flag in raw_rules.items():
        if name not in KNOWN_RULE_KEYS:
            return RuleConfig(), f"Unknown rule or category '{name}' in [rules]."
        if not isinstance(flag, bool):
            return RuleConfig(), f"[rules] value for '{name}' must be a boolean."
    return RuleConfig(dict(raw_rules)), None


# [L1] Merge Defaults With [thresholds] And Legacy Top-Level Keys
def _parse_thresholds(raw: dict[str, object]) -> tuple[ThresholdConfig, str | None]:
    merged: dict[str, bool | int | str] = dict(THRESHOLD_DEFAULTS)
    for name, expected in THRESHOLD_TYPES.items():
        found = _pick(raw, name, None)
        if found is None:
            continue
        if type(found) is not expected:
            return ThresholdConfig(), f"{name} must be of type {expected.__name__}."
        merged[name] = found
    if merged["complexity_mode"] not in COMPLEXITY_MODES:
        return ThresholdConfig(), f"complexity_mode must be one of {COMPLEXITY_MODES}."
    return ThresholdConfig(**merged), None  # type: ignore[arg-type]


# [L1] Read [boundaries]; exhaustive_dirs defaults ON once dirs are declared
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
    return BoundaryConfig(pure, shell, lists["extra_io_imports"], **flags), None


# [L1] Apply `topdown config set <key> <value>`
def _mutate_setting(toml_text: str, key: str, value: str | None) -> tuple[str | None, str | None]:
    section = SETTING_SECTIONS.get(key)
    if section is None or value is None:
        return None, f"Unknown or valueless setting '{key}'."
    literal, err = _coerce_value(key, value)
    if literal is None:
        return None, err
    return _rewrite_section(toml_text, section, {key}, [f"{key} = {literal}"])


# [L2] Drop Keys (whole multi-line values) From A Section, Append Lines, Validate Result
def _rewrite_section(
    text: str, section: str, drop: set[str], adds: list[str]
) -> tuple[str | None, str | None]:
    lines = text.splitlines()
    bounds = _section_bounds(lines, section)
    if bounds is None and not adds:
        return text, None
    if bounds is None:
        lines = [*lines, *([""] if lines else []), f"[{section}]"]
        bounds = (len(lines) - 1, len(lines))
    start, end = bounds
    kept: list[str] = []
    index = start + 1
    while index < end:
        stop = _value_end(lines, index, end) if _key_of_line(lines[index]) in drop else None
        if stop is None:
            kept.append(lines[index])
        index = (stop or index) + 1
    while kept and not kept[-1].strip():
        kept.pop()
    tail = [""] if end < len(lines) else []
    out = "\n".join([*lines[: start + 1], *kept, *adds, *tail, *lines[end:]]) + "\n"
    try:
        tomllib.loads(out)
    except tomllib.TOMLDecodeError as exc:
        return None, f"Refusing to write invalid topdown.toml: {exc}"
    return out, None


# [L2] Coerce CLI String Into A TOML Literal Using The Setting's Declared Type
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


# [L3] Locate [section] Body As (header_index, end_exclusive)
def _section_bounds(lines: list[str], section: str) -> tuple[int, int] | None:
    start = None
    for index, line in enumerate(lines):
        match = SECTION_PATTERN.match(line)
        if start is not None and match:
            return start, index
        if start is None and match and match.group(1) == section:
            start = index
    return None if start is None else (start, len(lines))


# [L3] Extract The Assigned Key Name From A TOML Line
def _key_of_line(line: str) -> str | None:
    match = KEY_PATTERN.match(line)
    return (match.group(1) or match.group(2)) if match else None


# [L3] Look Up A Key In [thresholds], [boundaries], then top level (legacy)
def _pick(raw: dict[str, object], name: str, default: object) -> object:
    for table_name in ("thresholds", "boundaries"):
        table = raw.get(table_name)
        if isinstance(table, dict) and name in table:
            return table[name]
    return raw.get(name, default)


# [L3] Keep Only String Entries From A TOML Array
def _str_list(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


# [L3] Normalize Directory Prefix To Bare Posix Form
def _norm_dir(entry: str) -> str:
    return entry.replace("\\", "/").strip().strip("/").removeprefix("./")


# [L3] Index Of The Last Line Of A (possibly multi-line) TOML Value Starting At `start`
def _value_end(lines: list[str], start: int, end: int) -> int:
    for stop in range(start, end):
        try:
            tomllib.loads("\n".join(lines[start : stop + 1]))
        except tomllib.TOMLDecodeError:
            continue
        return stop
    return end - 1
