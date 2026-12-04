"""The settings menu (`topdown config` on a terminal): see every setting, change one at a time.

It shows the real value and where it comes from, shows the lines that would change, asks, and
writes through the same guarded path as `topdown config set`. It never approves anything."""

from __future__ import annotations

import difflib
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import KNOWN_RULE_KEYS, TopdownConfig
from topdown.core.config_settings import (
    SETTINGS,
    SETTINGS_BY_KEY,
    VIEW_ONLY_LISTS,
    Setting,
    display_value,
    override_count,
    source_of,
    value_in,
)
from topdown.shell.config_cmd import plan_edit, read_current, write_config
from topdown.shell.config_origin import stricter_than_disk_notes
from topdown.shell.hook import is_lock_enabled
from topdown.shell.hook_basis import basis_for, order_notice
from topdown.shell.runner import CONFIG_FILENAME, find_config_path, load_effective_config
from topdown.shell.workspace_config import workspace_raw_for

YES_WORDS = ("y", "yes")
RULE_CHOICE = "r"
QUIT_WORDS = ("q", "quit", "")
LEVEL_WORDS = ("block", "warn", "off")
CANCELLED = "Nothing was written."
CHANGED_NOTE = "Nothing was written: {target} changed after this change was planned. Try again."
LOCKED_NOTE = (
    "Topdown config lock (TOPDOWN_LOCK_CONFIGS=1): this menu is view only. "
    "Ask a human to change settings."
)
HOOKS_USE_NOW = "Hooks use this change now."
HOOKS_WAIT = (
    "Hooks do not use this change yet: they judge with the approved config. "
    "Commit and push topdown.toml (or commit it in a local-only repo)."
)


class Console(NamedTuple):
    """How the menu talks: `ask` reads one answer, `say` prints one line."""

    ask: Callable[[str], str]
    say: Callable[[str], None]


class Choice(NamedTuple):
    """The setting key (or rule) a person picked and the value text they typed for it."""

    key: str
    value: str


# [L0] Entry Point: Open The Menu; Exit 0 When Done Or Cancelled, 2 On A Problem, 130 On Ctrl-C
def run_editor(
    config_path: Path | None,
    *,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
) -> int:
    target = config_path or find_config_path(Path.cwd()) or Path.cwd() / CONFIG_FILENAME
    console = Console(ask, say)
    try:
        return _menu_loop(target, config_path, console)
    except EOFError:
        say(f"\n{CANCELLED}")
        return 0
    except KeyboardInterrupt:
        say(f"\n{CANCELLED}")
        return 130


# [L1] Show The Menu, Take One Choice At A Time, Until The Person Quits
def _menu_loop(target: Path, config_path: Path | None, console: Console) -> int:
    wrote = False
    while True:
        config, raw, error = _load_state(target, config_path)
        if config is None:
            console.say(error)
            return 2
        numbered = _show_menu(
            target, config, raw, inherited=_inherited_raw(config_path), console=console
        )
        if is_lock_enabled():
            console.say(LOCKED_NOTE)
            return 0
        choice = console.ask("Number to change, r for a rule level, q to quit: ").strip().lower()
        if choice in QUIT_WORDS:
            console.say("Done." if wrote else CANCELLED)
            return 0
        wrote = _change_one(target, choice, numbered, console) or wrote


# [L2] The Effective Config And The File's Parsed Text, Or (None, {}, One Line Saying Why Not)
def _load_state(
    target: Path, config_path: Path | None
) -> tuple[TopdownConfig | None, dict[str, object], str]:
    config, error = load_effective_config(Path.cwd(), config_path)
    if error is not None:
        return None, {}, error
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, {}, f"Cannot read {target}: {exc}"
    return config, raw, ""


# [L2] The Parsed topdown.toml Of The [workspace] Root The Governing File Inherits ({} If None)
def _inherited_raw(config_path: Path | None) -> dict[str, object]:
    governing = config_path or find_config_path(Path.cwd())
    if governing is None:
        return {}
    return workspace_raw_for(governing).raw or {}


# [L2] Print Every Setting With Its Real Value And Source; Returns The Number Each One Got
def _show_menu(
    target: Path,
    config: TopdownConfig,
    raw: dict[str, object],
    *,
    inherited: dict[str, object],
    console: Console,
) -> dict[int, Setting]:
    say = console.say
    say(f"Topdown settings ({target if target.is_file() else 'defaults: no topdown.toml yet'})")
    numbered: dict[int, Setting] = {}
    for setting in SETTINGS:
        if setting.view_only:
            shown = display_value(value_in(config, setting))
            say(f"  -  {setting.key} = {shown}  [view only]")
            continue
        numbered[len(numbered) + 1] = setting
        say(f"  {len(numbered)}. {_row(setting, config, raw, inherited)}")
    say("  Advanced lists are view only; edit them in topdown.toml by hand:")
    say(f"    {', '.join(VIEW_ONLY_LISTS)} ({len(config.overrides)} path overrides set)")
    say("  Rule levels: r (see `topdown config show` for every level).")
    return numbered


# [L3] One Menu Row: Key, Real Value, Source And What It Means
def _row(
    setting: Setting, config: TopdownConfig, raw: dict[str, object], inherited: dict[str, object]
) -> str:
    notes = [source_of(raw, setting, inherited)]
    count = override_count(raw, setting)
    if count:
        noun, verb = ("override", "changes") if count == 1 else ("overrides", "change")
        notes.append(f"{count} path {noun} {verb} it for some paths")
    shown = display_value(value_in(config, setting))
    return f"{setting.key} = {shown}  ({', '.join(notes)}): {setting.help}"


# [L2] Handle One Menu Choice: Pick What To Change, Show Before/After, Confirm, Write
def _change_one(target: Path, choice: str, numbered: dict[int, Setting], console: Console) -> bool:
    if choice == RULE_CHOICE:
        picked = _pick_rule(console)
    else:
        picked = _pick_setting(choice, numbered, console)
    if picked is None:
        return False
    raw, final, error = plan_edit(target, "set", picked.key, picked.value)
    if final is None:
        console.say(error or "That change cannot be made.")
        return False
    diff = difflib.unified_diff(raw.splitlines(), final.splitlines(), n=0, lineterm="")
    changes = [row for row in diff if row[:1] in "+-" and not row.startswith(("+++", "---"))]
    if not changes:
        console.say("That is already the value. Nothing to change.")
        return False
    console.say("These lines would change:")
    for line in changes:
        console.say(f"  {line}")
    if console.ask("Write this change? [y/N] ").strip().lower() not in YES_WORDS:
        console.say(CANCELLED)
        return False
    return _write_and_report(target, raw, final, console)


# [L3] The Setting A Number Names And The Value Typed For It, Or None After Saying Why Not
def _pick_setting(choice: str, numbered: dict[int, Setting], console: Console) -> Choice | None:
    setting = numbered.get(int(choice)) if choice.isascii() and choice.isdigit() else None
    if setting is None:
        console.say(f"'{choice}' is not on the menu.")
        return None
    accepted = f" ({'/'.join(setting.choices)})" if setting.choices else ""
    hint = " (comma list)" if setting.kind == "list" else ""
    return Choice(
        setting.key, console.ask(f"New value for {setting.key}{accepted}{hint}: ").strip()
    )


# [L3] Ask Which Rule And Which Level; The Same Words `config set <rule> <level>` Takes
def _pick_rule(console: Console) -> Choice | None:
    rule = console.ask("Rule or category (for example LLM-03): ").strip()
    if rule not in KNOWN_RULE_KEYS or rule in SETTINGS_BY_KEY:
        console.say(f"'{rule}' is not a known rule.")
        return None
    return Choice(rule, console.ask(f"Level for {rule} ({'/'.join(LEVEL_WORDS)}): ").strip())


# [L3] Write Through The Guarded Writer, Then Say Whether The Hooks Already Use The Change
def _write_and_report(target: Path, planned_from: str, final: str, console: Console) -> bool:
    now, read_error = read_current(target)
    if read_error is not None or now != planned_from:
        console.say(CHANGED_NOTE.format(target=target))
        return False
    problem = write_config(target, final)
    if problem is not None:
        console.say(problem)
        return False
    console.say(f"Written to {target}.")
    config, error = load_effective_config(Path.cwd(), target)
    if error is None:
        basis = basis_for(Path(config.root_posix) / CONFIG_FILENAME, config)
        waiting = stricter_than_disk_notes(basis, Path(config.root_posix)) or order_notice(basis)
        console.say(HOOKS_WAIT if waiting else HOOKS_USE_NOW)
    return True


# [L1] Is This A Real Terminal On Both Ends (A Pipe Or A File Gets The Old Behaviour)
def is_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()
