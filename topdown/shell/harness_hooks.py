"""Hook JSON mergers and shape validation for the supported agent harnesses."""

from __future__ import annotations

import copy
from itertools import chain
from pathlib import Path
from typing import Protocol

from topdown.shell.git_deadline import HARNESS_HOOK_TIMEOUT_SECONDS

JsonMap = dict[str, object]
ANTIGRAVITY_MATCHER = (
    "edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file"
)
ANTIGRAVITY_GUARD_MATCHER = "run_command|" + ANTIGRAVITY_MATCHER
ANTIGRAVITY_STOP_TIMEOUT = 60  # Why: one Stop call checks every open workspace.
TOPDOWN_ANTIGRAVITY_COMMAND = "topdown hook --harness antigravity"
CLAUDE_MATCHER = "Edit|Write|MultiEdit"
TOPDOWN_HOOK_COMMAND = "topdown hook"
TOPDOWN_STOP_COMMAND = "topdown hook --event stop"
TOPDOWN_PRE_TOOL_COMMAND = "topdown hook --pre-tool"
PRE_TOOL_SHELL_MATCHER = "Bash|PowerShell"
PRE_TOOL_EDIT_MATCHER = "Edit|Write|MultiEdit|NotebookEdit"
TOPDOWN_DIGEST_COMMAND = "topdown hook --event session-start"
# Written by earlier releases; setup and uninstall replace or remove it, never keep it.
LEGACY_DIGEST_COMMAND = "topdown rules --digest"
LEGACY_HOOK_MARKER = "enforcement/run_hook.py"


# [L0]
def merge_claude_settings(payload: JsonMap, *, uninstall: bool, digest: bool = True) -> JsonMap:
    """Idempotently merge or remove Topdown's Claude entries (edit, Stop, guard, SessionStart)."""
    updated = copy.deepcopy(payload)
    hooks_raw = updated.get("hooks")
    hooks_map: JsonMap = dict(hooks_raw) if isinstance(hooks_raw, dict) else {}
    post_raw = hooks_map.get("PostToolUse")
    stop_raw = hooks_map.get("Stop")
    pre_raw = hooks_map.get("PreToolUse")
    post_list = list(post_raw) if isinstance(post_raw, list) else []
    stop_list = list(stop_raw) if isinstance(stop_raw, list) else []
    pre_list = list(pre_raw) if isinstance(pre_raw, list) else []
    start_raw = hooks_map.get("SessionStart")
    start_list = list(start_raw) if isinstance(start_raw, list) else []
    if uninstall or not digest:
        _set_or_drop(hooks_map, "SessionStart", remove_digest_hook(start_list))
    else:
        hooks_map["SessionStart"] = install_claude_digest(start_list)
    if uninstall:
        _set_or_drop(hooks_map, "PostToolUse", uninstall_claude_post_tool_use(post_list))
        _set_or_drop(hooks_map, "Stop", uninstall_claude_post_tool_use(stop_list))
        _set_or_drop(hooks_map, "PreToolUse", uninstall_claude_post_tool_use(pre_list))
        if hooks_map:
            updated["hooks"] = hooks_map
        else:
            updated.pop("hooks", None)
        return updated
    hooks_map["PostToolUse"] = install_claude_post_tool_use(post_list)
    hooks_map["Stop"] = install_claude_stop(stop_list)
    hooks_map["PreToolUse"] = install_claude_pre_tool(pre_list)
    updated["hooks"] = hooks_map
    return updated


# [L1]
def install_claude_digest(start_list: list[object]) -> list[object]:
    """Insert Topdown's `SessionStart` digest hook once, leaving other entries alone."""
    digest_cmd: JsonMap = {"type": "command", "command": TOPDOWN_DIGEST_COMMAND}
    return [*remove_digest_hook(start_list), {"hooks": [digest_cmd]}]


# [L2]
def remove_digest_hook(start_list: list[object]) -> list[object]:
    """Remove only Topdown's digest command from `SessionStart` entries."""
    cleaned: list[object] = []
    for entry in start_list:
        hooks = entry.get("hooks") if isinstance(entry, dict) else None
        if not isinstance(hooks, list) or not any(_is_digest_hook(hook) for hook in hooks):
            cleaned.append(entry)
            continue
        remaining = [hook for hook in hooks if not _is_digest_hook(hook)]
        if remaining:
            cleaned.append({**entry, "hooks": remaining})
    return cleaned


# [L3]
def _is_digest_hook(hook: object) -> bool:
    """True for the hook object that runs Topdown's digest (current command or the legacy one)."""
    return isinstance(hook, dict) and hook.get("command") in (
        TOPDOWN_DIGEST_COMMAND,
        LEGACY_DIGEST_COMMAND,
    )


# [L3]
def _set_or_drop(hooks_map: JsonMap, key: str, entries: list[object]) -> None:
    """Store a hook list under its event key, or remove the key when nothing is left."""
    if entries:
        hooks_map[key] = entries
    else:
        hooks_map.pop(key, None)


# [L1]
def install_claude_stop(stop_list: list[object]) -> list[object]:
    """Insert or upgrade Topdown's Claude `Stop` hook without duplicates or touching others."""
    cleaned = uninstall_claude_post_tool_use(stop_list)
    hook_objects = chain.from_iterable(_hook_objects(entry) for entry in stop_list)
    installed = next(
        (hook for hook in hook_objects if hook.get("command") == TOPDOWN_STOP_COMMAND), {}
    )
    stop_cmd: JsonMap = {
        **installed,
        "type": "command",
        "command": TOPDOWN_STOP_COMMAND,
    }
    return [*cleaned, {"hooks": [stop_cmd]}]


# [L1]
def install_claude_pre_tool(pre_list: list[object]) -> list[object]:
    """Replace Topdown's `PreToolUse` guard entries (shell tools, then settings edits)."""
    cleaned = uninstall_claude_post_tool_use(pre_list)
    guard: JsonMap = {"type": "command", "command": TOPDOWN_PRE_TOOL_COMMAND}
    return [
        *cleaned,
        {"matcher": PRE_TOOL_SHELL_MATCHER, "hooks": [guard]},
        {"matcher": PRE_TOOL_EDIT_MATCHER, "hooks": [guard]},
    ]


# [L3]
def _hook_objects(entry: object) -> list[JsonMap]:
    """The hook objects inside one settings entry (empty when it has none)."""
    hooks = entry.get("hooks") if isinstance(entry, dict) else None
    if not isinstance(hooks, list):
        return []
    return [hook_obj for hook_obj in hooks if isinstance(hook_obj, dict)]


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
            next_matcher = (
                CLAUDE_MATCHER if not other_hooks else entry.get("matcher", CLAUDE_MATCHER)
            )
            updated_list.append({**entry, "matcher": next_matcher, "hooks": next_hooks})
    if not placed:
        updated_list.append({"matcher": CLAUDE_MATCHER, "hooks": [target_cmd]})
    return updated_list


# [L2]
def merge_cursor_hooks(payload: JsonMap, *, uninstall: bool, digest: bool = True) -> JsonMap:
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


# [L1]
def merge_antigravity_hooks(
    payload: JsonMap, *, uninstall: bool, digest: bool = True
) -> JsonMap | None:
    """Idempotently set or delete the `topdown-guard` block in Antigravity `hooks.json`."""
    updated = copy.deepcopy(payload)
    if uninstall:
        updated.pop("topdown-guard", None)
        return updated if updated else None
    block: JsonMap = {
        "PostToolUse": [_antigravity_tool_hook(ANTIGRAVITY_MATCHER, "")],
        "PreToolUse": [_antigravity_tool_hook(ANTIGRAVITY_GUARD_MATCHER, " --pre-tool")],
        "PreInvocation": [_antigravity_handler(" --event pre-invocation")],
        "Stop": [{**_antigravity_handler(" --event stop"), "timeout": ANTIGRAVITY_STOP_TIMEOUT}],
    }
    if digest:
        block["SessionStart"] = [_antigravity_handler(" --event session-start")]
    updated["topdown-guard"] = block
    return updated


# [L2]
def _antigravity_tool_hook(matcher: str, flags: str) -> JsonMap:
    """One tool-event entry: a matcher and its handler."""
    return {"matcher": matcher, "hooks": [_antigravity_handler(flags)]}


# [L3]
def _antigravity_handler(flags: str) -> JsonMap:
    """One Antigravity command handler."""
    return {
        "type": "command",
        "command": TOPDOWN_ANTIGRAVITY_COMMAND + flags,
        "timeout": HARNESS_HOOK_TIMEOUT_SECONDS,
    }


# [L1]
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
    return _hooks_object_error(agent, target_path, hooks_obj)


# [L2]
def _hooks_object_error(agent: str, target_path: Path, hooks_obj: JsonMap) -> str | None:
    """Per-agent check of the nested `hooks` object's container types."""
    if agent == "claude":
        return (
            validate_claude_post_tool_use(target_path, hooks_obj.get("PostToolUse"))
            or validate_claude_post_tool_use(target_path, hooks_obj.get("Stop"), event="Stop")
            or validate_claude_post_tool_use(
                target_path, hooks_obj.get("PreToolUse"), event="PreToolUse"
            )
            or validate_claude_post_tool_use(
                target_path, hooks_obj.get("SessionStart"), event="SessionStart"
            )
        )
    after_edit = hooks_obj.get("afterFileEdit")
    if agent == "cursor" and after_edit is not None and not isinstance(after_edit, list):
        return f"Invalid 'hooks.afterFileEdit' array in {target_path}."
    return None


# [L3]
def validate_claude_post_tool_use(
    target_path: Path, post_tool_use: object, event: str = "PostToolUse"
) -> str | None:
    """Validate a Claude `hooks.<event>` list (PostToolUse or Stop) and entry hook containers."""
    if post_tool_use is None:
        return None
    if not isinstance(post_tool_use, list):
        return f"Invalid 'hooks.{event}' array in {target_path}."
    for entry in post_tool_use:
        if not isinstance(entry, dict):
            return f"Invalid entry in 'hooks.{event}' in {target_path}: expected object."
        nested_hooks = entry.get("hooks")
        if nested_hooks is not None and not isinstance(nested_hooks, list):
            return f"Invalid 'hooks' array inside '{event}' entry in {target_path}."
    return None


# [L3]
def is_topdown_hook_command(entry: object) -> bool:
    """Return True if a Claude or Cursor hook object invokes Topdown."""
    if not isinstance(entry, dict):
        return False
    cmd = entry.get("command")
    return isinstance(cmd, str) and (TOPDOWN_HOOK_COMMAND in cmd or LEGACY_HOOK_MARKER in cmd)


# [L3]
def merge_hooks(
    agent: str, payload: JsonMap, *, uninstall: bool, digest: bool = True
) -> JsonMap | None:
    """Merge or remove Topdown's hook block for one agent (`None` means delete the file).

    Only Claude Code and Antigravity have a session-start hook, so `digest` matters for those two.
    """
    merger = HOOK_MERGERS.get(agent)
    if merger is None:
        raise ValueError(f"Unsupported hook agent: {agent}")
    return merger(payload, uninstall=uninstall, digest=digest)


class HookMerger(Protocol):
    """Callable shape shared by the per-agent hook mergers."""

    def __call__(
        self, payload: JsonMap, *, uninstall: bool, digest: bool = True
    ) -> JsonMap | None: ...


HOOK_MERGERS: dict[str, HookMerger] = {
    "antigravity": merge_antigravity_hooks,
    "claude": merge_claude_settings,
    "cursor": merge_cursor_hooks,
}
