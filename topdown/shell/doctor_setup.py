"""Doctor rows for silent setup failures: missing or doubled hook entries, stale skills, digest."""

from __future__ import annotations

import importlib
import json
import shlex
import shutil
import subprocess
from pathlib import Path

import topdown
from topdown.shell.assets import (
    DIGEST_ASSET,
    DIGEST_MAX_LINES,
    build_skill_file_map,
    read_asset_text,
    resolve_assets_root,
    skill_names_for_agent,
)
from topdown.shell.harness_hooks import (
    TOPDOWN_DIGEST_COMMAND,
    TOPDOWN_HOOK_COMMAND,
    TOPDOWN_PRE_TOOL_COMMAND,
    TOPDOWN_STOP_COMMAND,
)
from topdown.shell.opencode_plugin import PLUGIN_RELPATH, build_opencode_plugin

Row = tuple[str, str, str]  # (name, "ok" | "warn", detail)
FIX = "run `topdown setup`"
HOOK_MISSING = "{label} entry missing"
HOOK_COUNT = "{label} entry present {found} times (expected {wanted})"
HOOKS_OK = "every Topdown hook entry is present exactly once"
NO_HOOKS = "no Topdown hooks found in Claude settings"  # neutral: setup history is not known here
NO_HOOKS_ROW: Row = ("hooks", "warn", f"{NO_HOOKS}; {FIX}")
PLUGIN_OK = "matches the packaged version"
PLUGIN_DIFFERS = "differs from the packaged version"
SKILLS_OK = "installed skill files match the packaged version"
SKILLS_MORE = "; and {extra} more"
SKILL_MISSING = "{skill}/{path} missing"
SKILL_DIFFERS = "{skill}/{path} differs from the packaged version"
EDITABLE_NOTE = "this repo's `core/digest.md` is what every session sees"
HOOK_PROBE_TIMEOUT_SECONDS = 5
CLAUDE_HOOK_MODULES = (
    "topdown.shell.hook",
    "topdown.shell.stop_check",
    "topdown.shell.pre_tool_guard",
)
# Each Topdown command, the settings event it lives in, and how many times setup writes it.
EXPECTED_HOOKS: tuple[tuple[str, str, str, int], ...] = (
    ("PostToolUse", TOPDOWN_HOOK_COMMAND, "edit check", 1),
    ("Stop", TOPDOWN_STOP_COMMAND, "Stop", 1),
    ("PreToolUse", TOPDOWN_PRE_TOOL_COMMAND, "guard", 2),
    ("SessionStart", TOPDOWN_DIGEST_COMMAND, "digest", 1),
)


# One Row Per Managed Claude Folder For Hooks And Skills, Plus One For The Digest
def harness_setup_rows(places: list[Path]) -> list[Row]:
    rows: list[Row] = []
    found = False
    for place in places:
        counts = _hook_counts(place / "settings.json")
        if any(counts.values()):
            found = True
            rows.append(_hook_row(place / "settings.json", counts))
        skills_row = _skills_row(place / "skills")
        if skills_row is not None:
            rows.append(skills_row)
    if not found and any(place.is_dir() for place in places):
        rows.insert(
            0, NO_HOOKS_ROW
        )  # Why: Claude Code is here, yet no Topdown hook is: say so once
    return [*rows, digest_row()]


# One Row Per OpenCode Folder That Holds Topdown's Plugin
def opencode_rows(folders: list[Path]) -> list[Row]:
    rows: list[Row] = []
    for folder in folders:
        plugin = folder / PLUGIN_RELPATH
        if not plugin.is_file():
            continue
        known = [build_opencode_plugin(digest=digest) for digest in (True, False)]
        current = plugin.read_text(encoding="utf-8", errors="replace") in known
        detail = PLUGIN_OK if current else f"{PLUGIN_DIFFERS}; {FIX}"
        rows.append((f"opencode plugin ({plugin})", "ok" if current else "warn", detail))
    return rows


# How Often Each Expected Topdown Command Appears In One Settings File (Unreadable: Zero)
def _hook_counts(settings_path: Path) -> dict[str, int]:
    counts = {command: 0 for _, command, _, _ in EXPECTED_HOOKS}
    try:
        hooks = json.loads(settings_path.read_text(encoding="utf-8")).get("hooks")
    except (OSError, ValueError, AttributeError):
        return counts
    if not isinstance(hooks, dict):
        return counts
    for event, command, _, _ in EXPECTED_HOOKS:
        entries = hooks.get(event)
        for entry in entries if isinstance(entries, list) else []:
            nested = entry.get("hooks") if isinstance(entry, dict) else None
            counts[command] += sum(
                1
                for hook in nested or []
                if isinstance(hook, dict) and hook.get("command") == command
            )
    return counts


# Warn When An Expected Entry Is Missing Or Written More Than Once
def _hook_row(settings_path: Path, counts: dict[str, int]) -> Row:
    problems: list[str] = []
    for _, command, label, wanted in EXPECTED_HOOKS:
        found = counts[command]
        if found == 0:
            problems.append(HOOK_MISSING.format(label=label))
        elif found != wanted:
            problems.append(HOOK_COUNT.format(label=label, found=found, wanted=wanted))
    name = f"setup hooks ({settings_path})"
    if not problems:
        return (name, "ok", HOOKS_OK)
    return (name, "warn", f"{'; '.join(problems)}; {FIX}")


# Installed Skill Folders Against The Packaged Files (None When No Skill Is Installed Here)
def _skills_row(skills_dir: Path) -> Row | None:
    names = skill_names_for_agent("claude")
    if not any((skills_dir / name).is_dir() for name in names):
        return None
    problems: list[str] = []
    for name in names:
        problems.extend(_skill_problems(skills_dir, name))
    name = f"setup skills ({skills_dir})"
    if not problems:
        return (name, "ok", SKILLS_OK)
    shown = "; ".join(problems[:3]) + (
        SKILLS_MORE.format(extra=len(problems) - 3) if len(problems) > 3 else ""
    )
    return (name, "warn", f"{shown}; {FIX}")


# What Differs Between One Installed Skill Folder And The Packaged Files
def _skill_problems(skills_dir: Path, skill_name: str) -> list[str]:
    problems: list[str] = []
    for rel_path, expected in build_skill_file_map(skill_name).items():
        installed = skills_dir / skill_name / rel_path
        if not installed.is_file():
            problems.append(SKILL_MISSING.format(skill=skill_name, path=rel_path))
        elif installed.read_text(encoding="utf-8") != expected:
            problems.append(SKILL_DIFFERS.format(skill=skill_name, path=rel_path))
    return problems


# The Packaged Digest Must Exist And Stay Within Its Line Budget
def digest_row() -> Row:
    try:
        lines = read_asset_text(DIGEST_ASSET).splitlines()
    except (OSError, ValueError):
        return ("digest", "warn", f"{DIGEST_ASSET} is not packaged; reinstall topdown")
    note = _editable_note()
    if len(lines) > DIGEST_MAX_LINES:
        return (
            "digest",
            "warn",
            f"{DIGEST_ASSET} has {len(lines)} lines (max {DIGEST_MAX_LINES}){note}",
        )
    return ("digest", "ok", f"{DIGEST_ASSET} is {len(lines)} lines (max {DIGEST_MAX_LINES}){note}")


# Names The Editable Install (Assets Read From The Repo, Not A Bundled Copy)
def _editable_note() -> str:
    if resolve_assets_root().name == "_assets":
        return ""
    return f"; {EDITABLE_NOTE}"


# Probe Installed Hook Command Executable, Reported Version, And Hook Module Imports
def hook_command_rows(places: list[Path]) -> list[Row]:
    executables = _installed_hook_executables(places)
    if not executables:
        return []
    rows = [_probe_hook_executable(executable) for executable in executables]
    import_row = _probe_hook_imports()
    if import_row is not None:
        rows.append(import_row)
    return rows


# Unique Executable Tokens From Installed Topdown Hook Commands In Settings Files
def _installed_hook_executables(places: list[Path]) -> list[str]:
    expected = {command for _, command, _, _ in EXPECTED_HOOKS}
    commands: list[str] = []
    for place in places:
        commands.extend(_settings_hook_commands(place / "settings.json"))
        commands.extend(_settings_hook_commands(place / "settings.local.json"))
    tokens = (_first_token(command) for command in commands if command in expected)
    return list(dict.fromkeys(token for token in tokens if token))


# Command Strings Under Every `hooks.<event>[].hooks[].command` In One Settings File
def _settings_hook_commands(settings_path: Path) -> list[str]:
    try:
        hooks = json.loads(settings_path.read_text(encoding="utf-8")).get("hooks")
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(hooks, dict):
        return []
    commands: list[str] = []
    for event, _, _, _ in EXPECTED_HOOKS:
        entries = hooks.get(event)
        for entry in entries if isinstance(entries, list) else []:
            nested = entry.get("hooks") if isinstance(entry, dict) else None
            commands.extend(
                hook["command"]
                for hook in nested or []
                if isinstance(hook, dict) and isinstance(hook.get("command"), str)
            )
    return commands


# First Shell Token Of A Command String (Fallback To Whitespace Split On Bad Quoting)
def _first_token(command: str) -> str:
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    return parts[0] if parts else ""


# Run `<executable> --version` With A Short Timeout And Compare Against Running Version
def _probe_hook_executable(executable: str) -> Row:
    name = f"hook command ({executable})"
    resolved = shutil.which(executable)
    if resolved is None:
        return (name, "fail", f"`{executable}` not found on PATH; installed hooks will fail")
    try:
        proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=HOOK_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return (name, "fail", f"{resolved} --version timed out after {HOOK_PROBE_TIMEOUT_SECONDS}s")
    except OSError as exc:
        return (name, "fail", f"cannot execute {resolved}: {exc}")
    if proc.returncode != 0:
        first = _first_line(proc.stderr or proc.stdout) or f"exit {proc.returncode}"
        return (name, "fail", f"{resolved} --version failed: {first}")
    reported = _first_line(proc.stdout)
    expected = f"topdown {topdown.__version__}"
    if reported != expected:
        detail = (
            f"{resolved} reports '{reported}' (running {expected}); check PATH or reinstall Topdown"
        )
        return (name, "warn", detail)
    return (name, "ok", f"{resolved} -> {reported}")


# Confirm Core Claude Hook Modules Import Cleanly Without Raising A Traceback
def _probe_hook_imports() -> Row | None:
    broken: list[str] = []
    for module_name in CLAUDE_HOOK_MODULES:
        try:
            importlib.import_module(module_name)
        except ImportError as exc:
            detail = _first_line(str(exc)) or type(exc).__name__
            broken.append(f"{module_name} ({detail})")
    if not broken:
        return None
    return ("hook imports", "fail", f"failed to import {', '.join(broken)}")


# First Non-Empty Line Of Text (Single-Line Doctor Detail)
def _first_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""
