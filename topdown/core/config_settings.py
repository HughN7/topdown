"""The one table of settings that `topdown config set` and the settings menu share (pure)."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from typing import NamedTuple

from topdown.core.config import (
    COMPLEXITY_MODES,
    INVALID_CONFIG_MESSAGE,
    SETTING_SECTIONS,
    THRESHOLD_TYPES,
    TopdownConfig,
    load_config_from_toml,
    mutate_rule_config,
)
from topdown.core.config_guard import Expectation, guard_reason, refusal_line
from topdown.core.config_order import ORDER_DIRECTIONS
from topdown.core.hook_config import BLOCK_ON_MODES
from topdown.core.toml_edit import SectionEdit, rewrite_section, set_top_level_text

LEGACY_TABLES = ("thresholds", "boundaries", "paths")


class Setting(NamedTuple):
    """One key a person may change: where it lives, what it accepts, and what it means."""

    key: str  # what `config set` takes (a [hook] key is written `hook.<name>`)
    table: str | None  # the TOML table that holds it; None is the top of the file
    kind: str  # "bool", "int", "choice" or "list"
    help: str  # one plain sentence
    choices: tuple[str, ...] = ()
    view_only: bool = False  # shown in the menu, never changed by it

    @property
    def name(self) -> str:
        return self.key.rsplit(".", 1)[-1]


SETTINGS: tuple[Setting, ...] = (
    Setting("max_function_lines", "thresholds", "int", "Longest function, in code lines."),
    Setting("max_nesting_depth", "thresholds", "int", "Deepest nesting of if/for/while blocks."),
    Setting("max_complexity", "thresholds", "int", "Highest cognitive complexity per function."),
    Setting(
        "complexity_mode",
        "thresholds",
        "choice",
        "What too-complex functions do: advisory (warn), error (block) or off.",
        COMPLEXITY_MODES,
    ),
    Setting("require_tier_tags", "thresholds", "bool", "Require a [L0]-[L3] comment on functions."),
    Setting("allow_loop_index_names", "thresholds", "bool", "Allow i, j, k as loop names."),
    Setting(
        "arity_exempt_decorators", "thresholds", "list", "Decorators that skip the argument count."
    ),
    Setting("ambient_params", "thresholds", "list", "Parameter names that do not count as inputs."),
    Setting("pure_dirs", "boundaries", "list", "Folders that must do no file or network work."),
    Setting("shell_dirs", "boundaries", "list", "Folders where file and network work lives."),
    Setting(
        "extra_io_imports", "boundaries", "list", "More imports that count as file or network work."
    ),
    Setting("exhaustive_dirs", "boundaries", "bool", "Every folder must be pure or shell."),
    Setting("use_default_io_imports", "boundaries", "bool", "Also use the built-in import list."),
    Setting("layers", "boundaries", "list", "Layer order, top first (advanced).", view_only=True),
    Setting("order", None, "choice", "Which side of a call to read first.", ORDER_DIRECTIONS),
    Setting("exclude_dirs", None, "list", "Folders Topdown never checks."),
    Setting("test_globs", "paths", "list", "Extra path patterns that count as tests."),
    Setting("not_test_globs", "paths", "list", "Path patterns that are not tests."),
    Setting("hook.block_on", "hook", "choice", "What a hook blocks on.", BLOCK_ON_MODES),
    Setting("hook.budget_ms", "hook", "int", "Time a hook may spend, in milliseconds."),
    Setting("hook.log", "hook", "bool", "Keep the hook event log."),
)
SETTINGS_BY_KEY: dict[str, Setting] = {setting.key: setting for setting in SETTINGS}
# Keys read from the first four tables by `config set` before this table existed
LEGACY_SET_KEYS = frozenset(SETTING_SECTIONS)
VIEW_ONLY_LISTS = ("overrides", "layers", "forbid")


# [L0] `mutate_rule_config` For Every Action; A Table Key Is Checked By The Table First, And A Key
# Only The Table Knows Is Written Here With The Same Guard (Changes Exactly That Key Or Refuses)
def mutate_config(
    text: str, *, action: str, key: str, value: str | None = None
) -> tuple[str | None, str | None]:
    setting = SETTINGS_BY_KEY.get(key)
    if action != "set" or setting is None or key in LEGACY_SET_KEYS:
        return mutate_rule_config(text, action=action, key=key, value=value)
    if value is None:
        return None, f"Unknown or valueless setting '{key}'."
    parsed, error = parse_value(setting, value)
    if parsed is None:
        return None, error
    return _write_new_key(text, setting, parsed)


# [L2] One Table-Only Key Written Into Its Table (Or The Top Of The File), Guarded And Re-Read
def _write_new_key(text: str, setting: Setting, parsed: object) -> tuple[str | None, str | None]:
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return None, INVALID_CONFIG_MESSAGE.format(error=exc)
    line = f"{setting.name} = {json.dumps(parsed, ensure_ascii=False)}"
    if setting.table is None:
        updated, error = set_top_level_text(text, setting.name, line), None
    else:
        edit = SectionEdit(setting.table, frozenset({setting.name}), (line,))
        updated, error = rewrite_section(text, edit)
    if updated is None:
        return None, error or refusal_line(setting.key, "the edit failed")
    expectation = Expectation(setting.table, frozenset(), ((setting.name, parsed),))
    reason = guard_reason(text, updated, expectation)
    if reason is not None:
        return None, refusal_line(setting.key, reason)
    _, load_error = load_config_from_toml(updated, "")
    if load_error is not None:
        return None, refusal_line(setting.key, load_error)
    return updated, None


# [L1] Text Taken For A Setting As (Value, None), Or (None, Why Not): The One Check Everyone Uses
def parse_value(setting: Setting, text: str) -> tuple[object | None, str | None]:
    if setting.kind == "list":
        return [item.strip() for item in text.split(",") if item.strip()], None
    if setting.kind == "bool" and text in ("true", "false"):
        return text == "true", None
    if setting.kind == "int" and text.isascii() and text.isdigit() and int(text) >= 1:
        return int(text), None
    if setting.kind == "choice" and text in setting.choices:
        return text, None
    return None, f"Invalid value '{text}' for {setting.key} ({_expected(setting)})."


# [L3] What A Setting Accepts, In Plain Words
def _expected(setting: Setting) -> str:
    if setting.kind == "choice":
        return "expected one of " + ", ".join(setting.choices)
    if setting.kind == "int":
        return "expected a whole number of 1 or more"
    return "expected true or false" if setting.kind == "bool" else "expected a comma list"


# [L1] The Value A Loaded Config Holds For A Setting (What Hooks And Checks Would Use)
def value_in(config: TopdownConfig, setting: Setting) -> object:
    if setting.table is None:
        return config.order if setting.key == "order" else list(config.exclude_dirs)
    held = getattr(config, setting.table)
    value = getattr(held, setting.name)
    return list(value) if isinstance(value, tuple) else value


# [L1] Where A Setting's Value Comes From: "file" When The File Sets It, "workspace" When The
# [workspace] root it inherits from sets it, else "default"
def source_of(
    raw: Mapping[str, object], setting: Setting, inherited: Mapping[str, object] | None = None
) -> str:
    if _in_file(raw, setting):
        return "file"
    if inherited is not None and _in_file(inherited, setting):
        return "workspace"
    return "default"


# [L3] Does The Parsed File Set This Key (In Its Own Table Or As A Legacy Top-Level Key)?
def _in_file(raw: Mapping[str, object], setting: Setting) -> bool:
    if setting.table is None:
        return setting.name in raw
    table = raw.get(setting.table)
    if isinstance(table, dict) and setting.name in table:
        return True
    return setting.table in LEGACY_TABLES and setting.name in raw


# [L2] How Many [[overrides]] Entries Change A Threshold Key For Some Paths
def override_count(raw: Mapping[str, object], setting: Setting) -> int:
    entries = raw.get("overrides")
    if setting.table != "thresholds" or not isinstance(entries, list):
        return 0
    return sum(
        1
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("thresholds"), dict)
        and setting.name in entry["thresholds"]
    )


# [L3] The Python Type Each Old Threshold Key Must Have (Kept Here So Tests Pin The Two Together)
def threshold_kind(key: str) -> str:
    expected = THRESHOLD_TYPES[key]
    return {bool: "bool", int: "int"}.get(expected, "choice")


# [L3] A Value The Way A Person Reads It
def display_value(value: object) -> str:
    if value is None:
        return "the built-in list"
    if isinstance(value, list):
        return "[" + ", ".join(value) + "]"
    return str(value).lower() if isinstance(value, bool) else str(value)
