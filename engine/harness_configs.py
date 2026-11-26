"""Pure harness path mapping, JSON pre-validation, and hook config mergers."""

from __future__ import annotations

import copy
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from engine.assets import SKILL_NAMES, copy_skill_bundle

SUPPORTED_AGENTS: tuple[str, ...] = ("antigravity", "claude", "cursor", "generic")
ANTIGRAVITY_MATCHER = (
    "edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file"
)
CLAUDE_MATCHER = "Edit|Write|MultiEdit"
TOPDOWN_HOOK_COMMAND = "topdown hook"
LEGACY_HOOK_MARKER = "enforcement/run_hook.py"

JsonMap = dict[str, object]


@dataclass(frozen=True)
class HarnessTargets:
    """Resolved hook, skill, and rule file paths for one `(agent, scope)` pair."""

    agent: str
    scope: str
    hooks_path: Path | None
    skills_dir: Path
    cursor_rule_path: Path | None = None


# [L0]
def sync_hook_json_file(agent: str, hooks_path: Path, *, uninstall: bool, dry_run: bool) -> str:
    """Install or uninstall Topdown's hook block inside a pre-validated JSON file."""
    existed = hooks_path.exists()
    if uninstall and not existed:
        return "missing"
    existing_obj: JsonMap = json.loads(hooks_path.read_text(encoding="utf-8")) if existed else {}
    if agent == "antigravity":
        merged = merge_antigravity_hooks(existing_obj, uninstall=uninstall)
    elif agent == "claude":
        merged = merge_claude_settings(existing_obj, uninstall=uninstall)
    elif agent == "cursor":
        merged = merge_cursor_hooks(existing_obj, uninstall=uninstall)
    else:
        raise ValueError(f"Unsupported hook agent: {agent}")
    if merged is None:
        if not dry_run:
            hooks_path.unlink()
        return "would_remove" if dry_run else "removed"
    if existed and merged == existing_obj:
        return "unchanged"
    if dry_run:
        return "would_update" if existed else "would_create"
    hooks_path.parent.mkdir(parents=True, exist_ok=True)
    hooks_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return "updated" if existed else "created"


# [L0]
def validate_json_targets(paths_with_agent: list[tuple[str, Path]]) -> str | None:
    """Pre-validate all existing JSON targets before mutating any harness files."""
    for agent, target_path in paths_with_agent:
        if not target_path.exists():
            continue
        try:
            raw_text = target_path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return f"Malformed JSON in {target_path}: {exc}"
        shape_error = validate_parsed_json_shape(agent, target_path, parsed)
        if shape_error is not None:
            return shape_error
    return None


# [L1]
def merge_claude_settings(payload: JsonMap, *, uninstall: bool) -> JsonMap:
    """Idempotently merge or remove Topdown's PostToolUse entry in Claude settings."""
    updated = copy.deepcopy(payload)
    hooks_raw = updated.get("hooks")
    hooks_map: JsonMap = dict(hooks_raw) if isinstance(hooks_raw, dict) else {}
    post_raw = hooks_map.get("PostToolUse")
    post_list = list(post_raw) if isinstance(post_raw, list) else []
    if uninstall:
        cleaned = uninstall_claude_post_tool_use(post_list)
        if cleaned:
            hooks_map["PostToolUse"] = cleaned
        else:
            hooks_map.pop("PostToolUse", None)
        if hooks_map:
            updated["hooks"] = hooks_map
        else:
            updated.pop("hooks", None)
        return updated
    hooks_map["PostToolUse"] = install_claude_post_tool_use(post_list)
    updated["hooks"] = hooks_map
    return updated


# [L2]
def validate_parsed_json_shape(agent: str, target_path: Path, parsed: object) -> str | None:
    """Check root and expected nested container types for an existing harness JSON file."""
    if not isinstance(parsed, dict):
        return f"Invalid JSON root in {target_path}: expected object."
    if agent == "antigravity":
        guard_entry = parsed.get("topdown-guard")
        if guard_entry is not None and not isinstance(guard_entry, dict):
            return f"Invalid 'topdown-guard' object in {target_path}."
        return None
    hooks_obj = parsed.get("hooks")
    if hooks_obj is None:
        return None
    if not isinstance(hooks_obj, dict):
        return f"Invalid 'hooks' object in {target_path}."
    if agent == "claude":
        return validate_claude_post_tool_use(target_path, hooks_obj.get("PostToolUse"))
    if agent == "cursor":
        after_edit = hooks_obj.get("afterFileEdit")
        if after_edit is not None and not isinstance(after_edit, list):
            return f"Invalid 'hooks.afterFileEdit' array in {target_path}."
    return None


# [L2]
def uninstall_claude_post_tool_use(post_list: list[object]) -> list[object]:
    """Remove only Topdown command entries from Claude `PostToolUse` hook groups."""
    cleaned: list[object] = []
    for entry in post_list:
        if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
            cleaned.append(entry)
            continue
        raw_hooks = entry["hooks"]
        if not any(is_topdown_hook_command(hook_obj) for hook_obj in raw_hooks):
            cleaned.append(entry)
            continue
        remaining = [hook_obj for hook_obj in raw_hooks if not is_topdown_hook_command(hook_obj)]
        if remaining:
            cleaned.append({**entry, "hooks": remaining})
    return cleaned


# [L2]
def install_claude_post_tool_use(post_list: list[object]) -> list[object]:
    """Insert or upgrade Topdown's Claude `PostToolUse` hook without duplicates."""
    target_cmd: JsonMap = {"type": "command", "command": TOPDOWN_HOOK_COMMAND}
    updated_list: list[object] = []
    placed = False
    for entry in post_list:
        if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
            updated_list.append(entry)
            continue
        raw_hooks = entry["hooks"]
        if not any(is_topdown_hook_command(hook_obj) for hook_obj in raw_hooks):
            updated_list.append(entry)
            continue
        other_hooks = [hook_obj for hook_obj in raw_hooks if not is_topdown_hook_command(hook_obj)]
        next_hooks = [*other_hooks, target_cmd] if not placed else other_hooks
        placed = True
        if next_hooks:
            next_matcher = CLAUDE_MATCHER if not other_hooks else entry.get("matcher", CLAUDE_MATCHER)
            updated_list.append({**entry, "matcher": next_matcher, "hooks": next_hooks})
    if not placed:
        updated_list.append({"matcher": CLAUDE_MATCHER, "hooks": [target_cmd]})
    return updated_list


# [L2]
def merge_cursor_hooks(payload: JsonMap, *, uninstall: bool) -> JsonMap:
    """Idempotently merge or remove Topdown's `afterFileEdit` entry in Cursor hooks."""
    updated = copy.deepcopy(payload)
    hooks_raw = updated.get("hooks")
    hooks_map: JsonMap = dict(hooks_raw) if isinstance(hooks_raw, dict) else {}
    after_raw = hooks_map.get("afterFileEdit")
    after_list = list(after_raw) if isinstance(after_raw, list) else []
    if uninstall:
        filtered = [entry for entry in after_list if not is_topdown_hook_command(entry)]
        if filtered:
            hooks_map["afterFileEdit"] = filtered
        else:
            hooks_map.pop("afterFileEdit", None)
        if hooks_map:
            updated["hooks"] = hooks_map
        else:
            updated.pop("hooks", None)
        return updated
    if "version" not in updated:
        updated["version"] = 1
    non_topdown = [entry for entry in after_list if not is_topdown_hook_command(entry)]
    hooks_map["afterFileEdit"] = [*non_topdown, {"command": TOPDOWN_HOOK_COMMAND}]
    updated["hooks"] = hooks_map
    return updated


# [L3]
def resolve_harness_targets(
    agent: str,
    scope: str,
    *,
    repo_root: Path,
    home_dir: Path,
) -> HarnessTargets:
    """Resolve hook config, skills directory, and rule shim paths for an agent/scope."""
    base_dir = repo_root if scope == "local" else home_dir
    if agent == "antigravity":
        if scope == "local":
            return HarnessTargets(
                agent=agent,
                scope=scope,
                hooks_path=base_dir / ".agents" / "hooks.json",
                skills_dir=base_dir / ".agents" / "skills",
            )
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=home_dir / ".gemini" / "config" / "hooks.json",
            skills_dir=home_dir / ".gemini" / "config" / "skills",
        )
    if agent == "claude":
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=base_dir / ".claude" / "settings.json",
            skills_dir=base_dir / ".claude" / "skills",
        )
    if agent == "cursor":
        rule_path = (base_dir / ".cursor" / "rules" / "topdown.mdc") if scope == "local" else None
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=base_dir / ".cursor" / "hooks.json",
            skills_dir=base_dir / ".cursor" / "skills",
            cursor_rule_path=rule_path,
        )
    if agent == "generic":
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=None,
            skills_dir=base_dir / ".agents" / "skills",
        )
    raise ValueError(f"Unsupported agent: {agent}")


# [L3]
def merge_antigravity_hooks(payload: JsonMap, *, uninstall: bool) -> JsonMap | None:
    """Idempotently set or delete the `topdown-guard` block in Antigravity `hooks.json`."""
    updated = copy.deepcopy(payload)
    if uninstall:
        updated.pop("topdown-guard", None)
        return updated if updated else None
    updated["topdown-guard"] = {
        "PostToolUse": [
            {
                "matcher": ANTIGRAVITY_MATCHER,
                "hooks": [{"type": "command", "command": TOPDOWN_HOOK_COMMAND, "timeout": 15}],
            }
        ]
    }
    return updated


# [L3]
def validate_claude_post_tool_use(target_path: Path, post_tool_use: object) -> str | None:
    """Validate Claude `hooks.PostToolUse` list and entry hook containers."""
    if post_tool_use is None:
        return None
    if not isinstance(post_tool_use, list):
        return f"Invalid 'hooks.PostToolUse' array in {target_path}."
    for entry in post_tool_use:
        if not isinstance(entry, dict):
            return f"Invalid entry in 'hooks.PostToolUse' in {target_path}: expected object."
        nested_hooks = entry.get("hooks")
        if nested_hooks is not None and not isinstance(nested_hooks, list):
            return f"Invalid 'hooks' array inside 'PostToolUse' entry in {target_path}."
    return None


# [L3]
def parse_agent_tokens(raw_value: str) -> tuple[str, ...] | None:
    """Parse comma-separated agent names, expanding `all` to `SUPPORTED_AGENTS`."""
    parts = [part.strip().lower() for part in raw_value.split(",")]
    if not parts or any(not part for part in parts):
        return None
    expanded: list[str] = []
    for part in parts:
        if part == "all":
            expanded.extend(SUPPORTED_AGENTS)
        elif part in SUPPORTED_AGENTS:
            expanded.append(part)
        else:
            return None
    return tuple(dict.fromkeys(expanded))


# [L3]
def is_topdown_hook_command(entry: object) -> bool:
    """Return True if a Claude or Cursor hook object invokes Topdown."""
    if not isinstance(entry, dict):
        return False
    cmd = entry.get("command")
    return isinstance(cmd, str) and (TOPDOWN_HOOK_COMMAND in cmd or LEGACY_HOOK_MARKER in cmd)


# [L3]
def sync_skill_directory(target: HarnessTargets, *, uninstall: bool, dry_run: bool) -> list[JsonMap]:
    """Install or remove Topdown's bundled skill folders inside `target.skills_dir`."""
    skill_actions: list[JsonMap] = []
    for skill_name in SKILL_NAMES:
        skill_dir = target.skills_dir / skill_name
        if not uninstall:
            status = copy_skill_bundle(skill_name, target.skills_dir, dry_run=dry_run)
        elif not skill_dir.exists():
            status = "missing"
        elif dry_run:
            status = "would_remove"
        else:
            shutil.rmtree(skill_dir)
            status = "removed"
        skill_actions.append(
            {"agent": target.agent, "scope": target.scope, "kind": "skill", "path": str(skill_dir), "status": status}
        )
    return skill_actions


# [L3]
def sync_cursor_rule_file(rule_path: Path, content: str, *, uninstall: bool, dry_run: bool) -> str:
    """Create, update, or remove local `.cursor/rules/topdown.mdc`."""
    existed = rule_path.exists()
    if uninstall:
        if not existed:
            return "missing"
        if not dry_run:
            rule_path.unlink()
        return "would_remove" if dry_run else "removed"
    if existed and rule_path.read_text(encoding="utf-8") == content:
        return "unchanged"
    if dry_run:
        return "would_update" if existed else "would_create"
    rule_path.parent.mkdir(parents=True, exist_ok=True)
    rule_path.write_text(content, encoding="utf-8")
    return "updated" if existed else "created"


# [L3]
def format_setup_text(manifest: JsonMap) -> str:
    """Format a human-readable summary for `topdown setup` or `topdown uninstall`."""
    mode = "uninstall" if manifest.get("uninstall") else "setup"
    dry_suffix = " (dry-run)" if manifest.get("dry_run") else ""
    agents = manifest.get("agents")
    agents_str = ", ".join(agents) if isinstance(agents, list) else ""
    lines = [f"Topdown {mode}{dry_suffix} [scope={manifest.get('scope')}, agents={agents_str}]"]
    raw_actions = manifest.get("actions")
    action_items = raw_actions if isinstance(raw_actions, list) else []
    for entry in action_items:
        if isinstance(entry, dict):
            lines.append(
                f"  - {entry.get('agent')}/{entry.get('scope')} {entry.get('kind')}: "
                f"{entry.get('path')} -> {entry.get('status')}"
            )
    raw_notes = manifest.get("notes")
    note_items = raw_notes if isinstance(raw_notes, list) else []
    for note in note_items:
        lines.append(f"Note: {note}")
    return "\n".join(lines)
