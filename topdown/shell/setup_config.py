"""Setup's config questions: folder hints, keys a file already sets, safe edits, and the writes.

Setup never runs the repo scan, so folder candidates come from directory names alone. Answers are
recorded as `(key, value)` edits that `apply_config_edits` writes with the same writers `config set`
uses, only when the file's shape can be edited safely.
"""

from __future__ import annotations

import codecs
import contextlib
import copy
import json
import os
import re
import secrets
import stat
import tomllib
from dataclasses import replace
from pathlib import Path

from topdown.core.config_order import DEFAULT_ORDER
from topdown.core.toml_edit import (
    INVALID_TOML_MESSAGE,
    SectionEdit,
    rewrite_section,
    set_top_level_text,
)
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.init_propose import (
    ALL_KEYS,
    ConfigAnswers,
    ConfigDefaults,
    DirHints,
    ask_config_answers,
)
from topdown.shell.init_scan import CONTAINER_DIRS, hint_of
from topdown.shell.init_toml import set_threshold_text
from topdown.shell.runner import load_effective_config
from topdown.shell.setup_support import SetupOptions

BOUNDARY_KEYS = ("pure_dirs", "shell_dirs", "exhaustive_dirs")
THRESHOLD_KEYS = ("require_tier_tags", "allow_loop_index_names")
TABLE_SHAPE = re.compile(r"^\s*(boundaries|thresholds)\s*[.=]")
REFUSAL_LINE = (
    "topdown.toml cannot be edited safely ({reason}); no config questions were asked. "
    "Edit it by hand."
)
ConfigEdit = tuple[str, object]


# [L0] Ask The Config Questions Setup Owns; Returns The Options With The Answers As Edits (None:
# Cancelled). A File That Cannot Be Edited Safely Gets One Line Instead Of Questions
def ask_setup_config(options: SetupOptions, repo_root: Path) -> SetupOptions | None:
    toml_path = repo_root / "topdown.toml"
    existing = toml_path.is_file()
    raw = _parsed(toml_path) if existing else {}
    wanted = ALL_KEYS - _keys_set(raw or {}) if existing else ALL_KEYS
    if not wanted:
        return options
    refusal = edit_refusal(toml_path) if existing else None
    if refusal is not None:
        print(REFUSAL_LINE.format(reason=refusal))
        return options
    preset = ConfigAnswers(
        require_tier_tags=options.tier_tags, allow_loop_index_names=options.loop_names
    )
    defaults = _defaults(repo_root, existing)
    hints = dir_hints(repo_root)
    if existing:  # Why: Enter on an existing config must change nothing, so nothing is preselected
        hints = DirHints(hints.source_dirs)
    answers = ask_config_answers(hints, wanted, preset, defaults)
    if answers is None:
        return None
    edits = _edits(answers, preset, existing=existing, defaults=defaults)
    return replace(options, config_edits=(*options.config_edits, *edits))


# [L1] Folder Choices From Directory Names Alone: Top-Level Folders, And The Folders Inside A
# Container Such As src/ (No File Is Read, So This Is Not The Findings Scan)
def dir_hints(root_dir: Path) -> DirHints:
    names: list[str] = []
    for child in _subdirs(root_dir):
        inside = _subdirs(child) if child.name in CONTAINER_DIRS else []
        names.extend(f"{child.name}/{grand.name}" for grand in inside)
        if not inside:
            names.append(child.name)
    dirs = tuple(sorted(names))
    return DirHints(
        dirs,
        tuple(name for name in dirs if hint_of(name) == "pure"),
        tuple(name for name in dirs if hint_of(name) == "shell"),
    )


# [L1] Write The Answers Into topdown.toml (Created When Missing); The Status Word, Or "not
# changed" With The Reason When The File Is Left Alone (Read-Only, Unsafe Shape, Failed Write)
def apply_config_edits(toml_path: Path, edits: tuple[ConfigEdit, ...], *, dry_run: bool) -> str:
    existed = toml_path.is_file()
    refusal = edit_refusal(toml_path) if existed and edits else None
    if refusal is not None:
        return f"not changed: {refusal}"
    current = toml_path.read_text(encoding="utf-8") if existed else ""
    updated, error = edited_text(current, edits)
    if updated is None:
        return f"not changed: {error}"
    if updated == current:
        return "unchanged"
    if dry_run:
        return "would_update" if existed else "would_create"
    try:
        _write_atomically(toml_path, updated)
    except OSError as exc:
        return f"not changed: {exc.strerror or exc}"
    return "updated" if existed else "created"


# [L2] Replace The File's Text In One Step: A Temp File Beside The Real One (Symlinks Are
# Followed), Then os.replace; A Failed Write Removes The Temp And Leaves The Old File As It Was
def _write_atomically(toml_path: Path, text: str) -> None:
    target = toml_path.resolve()
    temp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        _write_temp(temp, text, target)
        os.replace(temp, target)
    except OSError:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise


# [L3] Write The Temp File Exclusively (Default Mode), Then Give It The Old File's Mode
def _write_temp(temp: Path, text: str, target: Path) -> None:
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    if target.exists():
        os.chmod(temp, stat.S_IMODE(target.stat().st_mode))


# [L1] Why The Edits Cannot Be Applied To The Existing File (None When They Can, Or No File Yet)
def config_edits_error(toml_path: Path, edits: tuple[ConfigEdit, ...]) -> str | None:
    if not edits or not toml_path.is_file():
        return None
    refusal = edit_refusal(toml_path)
    if refusal is not None:
        return REFUSAL_LINE.format(reason=refusal)
    return edited_text(toml_path.read_text(encoding="utf-8"), edits)[1]


# [L2] Why topdown.toml cannot be edited safely (CRLF, BOM, not UTF-8, invalid or repeated TOML,
# Inline/Dotted [boundaries] Or [thresholds], Read-Only), Or None When It Can
def edit_refusal(toml_path: Path) -> str | None:
    try:
        raw = toml_path.read_bytes()
    except OSError as exc:
        return f"it cannot be read: {exc.strerror or exc}"
    if raw.startswith(codecs.BOM_UTF8):
        return "it starts with a byte-order mark"
    if b"\r" in raw:
        return "it uses Windows (CRLF) line endings"
    try:
        text = raw.decode("utf-8")
        tomllib.loads(text)
    except UnicodeDecodeError:
        return "it is not valid UTF-8"
    except tomllib.TOMLDecodeError as exc:
        return f"it is not valid TOML: {exc}"
    if _has_other_line_breaks(text):
        return "it has a line break other than LF (such as U+2028)"
    if any(TABLE_SHAPE.match(line) for line in text.splitlines()):
        return "it writes boundaries or thresholds as an inline table or dotted keys"
    return None if os.access(toml_path, os.W_OK) else "it is read-only"


# [L3] Whether The Text Has A Line Break Other Than LF: str.splitlines Splits Where Splitting On
# LF Does Not (A Final Newline Is Ignored), So Edited Lines Would Not Be The Lines Read
def _has_other_line_breaks(text: str) -> bool:
    if not text:
        return False
    lf_lines = text[:-1].split("\n") if text.endswith("\n") else text.split("\n")
    return text.splitlines() != lf_lines


# [L2] The Text After All Edits, Or (None, Why) When One Would Make Invalid TOML Or Change More
# Than Its Own Key. The Guard Compares Parsed Settings, So Layout And Comments Are Not Compared
def edited_text(text: str, edits: tuple[ConfigEdit, ...]) -> tuple[str | None, str | None]:
    for key, value in edits:
        updated, error = _with_edit(text, key, value)
        if updated is None:
            return None, error
        try:
            expected = _expected_parse(tomllib.loads(text), key, value)
            written = tomllib.loads(updated)
        except tomllib.TOMLDecodeError as exc:
            return None, INVALID_TOML_MESSAGE.format(error=exc)
        if expected is None or written != expected:
            return None, f"the {key} edit would change more than that one setting"
        text = updated
    return text, None


# [L3] The Parsed File As It Should Read After One Edit: The Same Settings With Only The Edited
# Key Changed (None When The Table It Belongs In Is Not A Table, As In An Array Of Tables)
def _expected_parse(parsed: dict[str, object], key: str, value: object) -> dict[str, object] | None:
    expected = copy.deepcopy(parsed)
    if key == "order":
        expected[key] = value
        return expected
    threshold = key in THRESHOLD_KEYS
    table_name = "thresholds" if threshold else "boundaries"
    stored = bool(value) if threshold else json.loads(json.dumps(value))
    table = expected.setdefault(table_name, {})
    if not isinstance(table, dict):
        return None
    table[key] = stored
    return expected


# [L2] The Edits To Write: A New Config Records Every Answer; An Existing One Only What Changed
def _edits(
    answers: ConfigAnswers, preset: ConfigAnswers, *, existing: bool, defaults: ConfigDefaults
) -> list[ConfigEdit]:
    given = {
        "pure_dirs": answers.pure_dirs or None,
        "shell_dirs": answers.shell_dirs or None,
        "exhaustive_dirs": answers.exhaustive_dirs,
        "order": answers.order,
        "require_tier_tags": answers.require_tier_tags,
        "allow_loop_index_names": answers.allow_loop_index_names,
    }
    unchanged = {
        "order": defaults.order,
        "require_tier_tags": defaults.tier_tags,
        "allow_loop_index_names": defaults.loop_names,
    }
    flagged = {
        "require_tier_tags": preset.require_tier_tags,
        "allow_loop_index_names": preset.allow_loop_index_names,
    }
    edits: list[ConfigEdit] = []
    for key, value in given.items():
        if value is None or flagged.get(key) is not None:
            continue
        if existing and key in unchanged and value == unchanged[key]:
            continue
        edits.append((key, list(value) if isinstance(value, tuple) else value))
    return edits


# [L2] What Enter Means: A New Config Gets The Recommended Answers, An Existing One Its Current Ones
def _defaults(repo_root: Path, existing: bool) -> ConfigDefaults:
    if not existing:
        return ConfigDefaults()
    config, error = load_effective_config(repo_root, None)
    if error is not None:
        return ConfigDefaults(order=DEFAULT_ORDER)
    return ConfigDefaults(
        tier_tags=config.thresholds.require_tier_tags,
        loop_names=config.thresholds.allow_loop_index_names,
        order=DEFAULT_ORDER,
        order_note=f"currently {DEFAULT_ORDER}, the default",
    )


# [L2] The File As A Dict, Or None When It Cannot Be Read As UTF-8 TOML
def _parsed(toml_path: Path) -> dict[str, object] | None:
    text = read_text_or_none(toml_path)
    try:
        return None if text is None else tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


# [L3] The Text Of A File, None When There Is No File Or It Cannot Be Read As UTF-8 (Callers Say
# So To The User; Nothing Here Raises)
def read_text_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else None
    except (OSError, UnicodeDecodeError):
        return None


# [L3] The Text With One Answer Written By The Writer For Its Kind Of Key
def _with_edit(text: str, key: str, value: object) -> tuple[str | None, str | None]:
    if key == "order":
        return set_top_level_text(text, key, f"order = {json.dumps(value)}"), None
    if key in THRESHOLD_KEYS:
        return set_threshold_text(text, key, enabled=bool(value)), None
    edit = SectionEdit("boundaries", frozenset({key}), (f"{key} = {json.dumps(value)}",))
    return rewrite_section(text, edit)


# [L3] The Onboarding Keys A Parsed File Already Sets (In Its Table Or Legacy Top Level)
def _keys_set(raw: dict[str, object]) -> frozenset[str]:
    names: set[str] = set()
    for key in (*BOUNDARY_KEYS, *THRESHOLD_KEYS):
        table = raw.get("boundaries" if key in BOUNDARY_KEYS else "thresholds")
        if key in raw or (isinstance(table, dict) and key in table):
            names.add(key)
    return frozenset(names | ({"order"} if "order" in raw else set()))


# [L3] Visible Sub-Folders Of A Folder That The Scan Would Not Skip, In Name Order
def _subdirs(folder: Path) -> list[Path]:
    try:
        children = sorted(folder.iterdir())
    except OSError:
        return []
    return [
        child
        for child in children
        if child.is_dir() and not child.name.startswith(".") and not is_skipped_dir_name(child.name)
    ]
