"""The settings summary for one topdown.toml: values from the dataclasses, sources from the file."""

from __future__ import annotations

import tomllib
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from topdown.core.bands import BAND_SOURCE_KEYS, band_payload
from topdown.core.config import SETTING_SECTIONS, TopdownConfig
from topdown.core.config_checks import show
from topdown.core.config_summary import BANDS_KEY, build_rows, summary_lines
from topdown.core.rule_levels import rule_level
from topdown.core.rule_table import ROWS_BY_KEY, default_level
from topdown.shell.config_cmd import config_payload
from topdown.shell.workspace_config import read_config_file

MAX_NAMED = 5
LEVELS = ("block", "warn", "off")
FILE_TABLES = ("thresholds", "boundaries", "paths")


# [L0] The Summary Lines For The topdown.toml At config_path (Empty When It Cannot Be Read)
def settings_summary(config_path: Path | None) -> list[str]:
    if config_path is None or not config_path.is_file():
        return []
    config, error = read_config_file(config_path)
    if error is not None:
        return []
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return []
    rows = build_rows(
        flat_settings(config),
        flat_settings(TopdownConfig()),
        _spelled(raw),
        overridden=_overridden(raw),
        settable=frozenset(SETTING_SECTIONS),
    )
    return summary_lines(rows, (_rules_note(config), *_overrides_note(config)))


# [L1] Every Setting As A Flat Key -> JSON-Ready Value, Straight From The Config Dataclasses
def flat_settings(config: TopdownConfig) -> dict[str, object]:
    payload = config_payload(config, None)
    bands = band_payload(config.thresholds.bands)
    thresholds = {
        key: value
        for key, value in payload_table(payload, "thresholds").items()
        if key not in bands
    }
    flat: dict[str, object] = {**thresholds, BANDS_KEY: bands}
    flat.update(payload_table(payload, "boundaries"))
    flat.update(asdict(config.paths))
    flat.update({f"hook.{key}": value for key, value in payload_table(payload, "hook").items()})
    flat["exclude_dirs"] = payload["exclude_dirs"]
    flat["order"] = payload["order"]
    flat["overrides"] = len(config.overrides)
    return flat


# [L3] One Section Of A config_payload As A Dict (Empty When It Is Not A Table)
def payload_table(payload: dict[str, object], name: str) -> dict[str, object]:
    table = payload[name]
    return table if isinstance(table, dict) else {}


# [L2] The Flat Keys The File Spells: In Its Tables, At The Top Level (Legacy), Or As A Band
def _spelled(raw: dict[str, object]) -> frozenset[str]:
    names: set[str] = {key for key in raw if not isinstance(raw[key], dict | list)}
    for table in FILE_TABLES:
        found = raw.get(table)
        names.update(found if isinstance(found, dict) else ())
    hook = raw.get("hook")
    names.update(f"hook.{key}" for key in (hook if isinstance(hook, dict) else ()))
    names.update(key for key in ("exclude_dirs", "order", "overrides") if key in raw)
    thresholds = raw.get("thresholds")
    tables = [value for value in (thresholds or {}).values() if isinstance(value, dict)]
    if names & BAND_SOURCE_KEYS or tables:
        names.add(BANDS_KEY)
    return frozenset(names)


# [L2] The Flat Keys An [[overrides]] Entry Also Sets For Some Paths
def _overridden(raw: dict[str, object]) -> frozenset[str]:
    names: set[str] = set()
    entries = raw.get("overrides")
    for entry in entries if isinstance(entries, list) else ():
        table = entry.get("thresholds") if isinstance(entry, dict) else None
        names.update(table if isinstance(table, dict) else ())
    if names & BAND_SOURCE_KEYS:
        names.add(BANDS_KEY)
    return frozenset(names)


# [L2] "rules: N checks (counts by effective level)", Then Which [rules] Entries Move Any Check Off
# Its Default. Counted Over The Rule Table, So A Rule Switched Off Counts Each Check It Covers
def _rules_note(config: TopdownConfig) -> str:
    overrides = config.rules.overrides
    counts = Counter[str]()
    moved: set[str] = set()
    for key in ROWS_BY_KEY:
        rule, _, category = key.partition("/")
        level = rule_level(rule, category or None, overrides)
        counts[level] += 1
        if level != default_level(key):
            moved.add(key)
    split = ", ".join(f"{counts[level]} {level}" for level in LEVELS if counts[level])
    head = f"rules: {len(ROWS_BY_KEY)} checks ({split})"
    if not moved:
        return f"{head}, all at their default levels"
    named = []
    for key in overrides:
        rule, _, category = key.partition("/")
        if any(row == key or row.startswith(f"{key}/") for row in moved):
            named.append(f"{show(key)}={show(rule_level(rule, category or None, overrides))}")
    shown = ", ".join(named[:MAX_NAMED])
    more = f" (+{len(named) - MAX_NAMED} more)" if len(named) > MAX_NAMED else ""
    return f"{head}; {len(moved)} differ from default: {shown}{more}; edit [rules] in topdown.toml"


# [L2] One Line About [[overrides]] Entries When There Are Any (Their Globs, Capped)
def _overrides_note(config: TopdownConfig) -> tuple[str, ...]:
    if not config.overrides:
        return ()
    globs: list[str] = []
    for entry in config.overrides:
        globs.extend(show(glob) for glob in entry.globs)
    shown = ", ".join(globs[:MAX_NAMED]) + (", ..." if len(globs) > MAX_NAMED else "")
    return (f"overrides: {len(config.overrides)} entries for {shown} (* marks settings they set)",)
