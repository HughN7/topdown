"""Doctor rows for silent setup failures: missing or doubled hook entries, stale skills, digest."""

from __future__ import annotations

import json
from pathlib import Path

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
# Each Topdown command, the settings event it lives in, and how many times setup writes it.
EXPECTED_HOOKS: tuple[tuple[str, str, str, int], ...] = (
    ("PostToolUse", TOPDOWN_HOOK_COMMAND, "edit check", 1),
    ("Stop", TOPDOWN_STOP_COMMAND, "Stop", 1),
    ("PreToolUse", TOPDOWN_PRE_TOOL_COMMAND, "guard", 2),
    ("SessionStart", TOPDOWN_DIGEST_COMMAND, "digest", 1),
)


# [L1] One Row Per Managed Claude Folder For Hooks And Skills, Plus One For The Digest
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


# [L1] One Row Per OpenCode Folder That Holds Topdown's Plugin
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


# [L3] How Often Each Expected Topdown Command Appears In One Settings File (Unreadable: Zero)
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


# [L2] Warn When An Expected Entry Is Missing Or Written More Than Once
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


# [L2] Installed Skill Folders Against The Packaged Files (None When No Skill Is Installed Here)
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


# [L3] What Differs Between One Installed Skill Folder And The Packaged Files
def _skill_problems(skills_dir: Path, skill_name: str) -> list[str]:
    problems: list[str] = []
    for rel_path, expected in build_skill_file_map(skill_name).items():
        installed = skills_dir / skill_name / rel_path
        if not installed.is_file():
            problems.append(SKILL_MISSING.format(skill=skill_name, path=rel_path))
        elif installed.read_text(encoding="utf-8") != expected:
            problems.append(SKILL_DIFFERS.format(skill=skill_name, path=rel_path))
    return problems


# [L2] The Packaged Digest Must Exist And Stay Within Its Line Budget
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


# [L3] Names The Editable Install (Assets Read From The Repo, Not A Bundled Copy)
def _editable_note() -> str:
    if resolve_assets_root().name == "_assets":
        return ""
    return f"; {EDITABLE_NOTE}"
