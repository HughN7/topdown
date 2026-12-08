"""`topdown hook`: PostToolUse enforcement with root-anchored TOPDOWN_LOCK_CONFIGS."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.assets import run_digest_cli
from topdown.shell.git import memoized_git_roots
from topdown.shell.git_deadline import hook_git_deadline
from topdown.shell.hook_basis import HookBasis, basis_for, is_excluded_under
from topdown.shell.hook_report import HookOutcome, analyze_and_report, unchecked_outcome
from topdown.shell.hook_session import session_id, set_session
from topdown.shell.runner import find_config_path, load_effective_config
from topdown.shell.tier_tag_notice import tier_tag_removed_notice

LOCKED_ROOT_FILES = frozenset({"agents.md", "claude.md"})
LOCKED_RULE_DIRS = frozenset({"core", "languages", "zones"})
LOCK_ENABLED_VALUES = frozenset({"1", "true", "yes"})
CURSOR_RULE_PARTS = (".cursor", "rules", "topdown.mdc")
CONFIG_FILENAME = "topdown.toml"
APPROVED_ORIGINS = frozenset({"base"})
LOCK_REFUSAL = (
    "Topdown config lock (TOPDOWN_LOCK_CONFIGS=1): Refusing edit to '{target}'. "
    "Refactor source code instead of weakening rules/config; "
    "ask a human to approve rule changes."
)
PAYLOAD_PATH_KEYS = ("Path", "TargetFile", "AbsolutePath", "file_path", "path")


# [entry] Run The Hook: Exit 2 Blocks (Violations Or Config Lock), 0 Is Always Silent-Safe
def run_hook_payload(
    raw_input: str | None = None,
    *,
    always: bool = False,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
) -> int:
    if raw_input is None:
        raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    target, has_event = extract_hook_payload(raw_input)
    set_session(_payload_session(raw_input))
    with hook_git_deadline(), memoized_git_roots():
        outcome = evaluate_hook_target(
            target, always=always, block_rules=block_rules, file_rules=file_rules
        )
    return finish_clean_hook(has_event, outcome.context) if outcome.code == 0 else outcome.code


# [entry] `topdown hook --event session-start`: the digest only where a topdown.toml governs the cwd
def run_session_start_hook(raw_input: str | None = None, *, always: bool = False) -> int:
    if raw_input is None:
        raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    # Why: the SessionStart hook is global, so it must stay silent in repos that do not use Topdown.
    cwd = _session_cwd(raw_input)
    config_path = find_config_path(cwd)
    if not always and config_path is None:
        return 0
    code = run_digest_cli(["--digest"])
    if code == 0 and config_path is not None:
        notice = tier_tag_removed_notice(cwd, config_path)
        if notice:
            print(notice)
    return code


# The Working Folder Of A SessionStart Payload (the process cwd when the payload has none)
def _session_cwd(raw_input: str) -> Path:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        payload = None
    raw_cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        return Path(raw_cwd)
    return Path.cwd()


# The Session Id In A Raw Hook Payload ("" When It Has None Or Is Not JSON)
def _payload_session(raw_input: str) -> str:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        return ""
    return session_id(payload) if isinstance(payload, dict) else ""


# Gate One Hook Target (Exit Code 2 Blocks, 0 Means Silent-Safe Skip Or Clean)
def evaluate_hook_target(
    target: Path | None,
    *,
    always: bool,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None,
    file_rules: Sequence[FileRule] | None,
) -> HookOutcome:
    if target is None or not is_hookable_file(target):
        return HookOutcome(0, "")
    config_path = find_config_path(target.parent)
    config, cfg_error = load_effective_config(target.parent, None)
    basis = basis_for(target, config) if config_path is None and cfg_error is None else None
    if not always and config_path is None:
        if basis is None or not is_governed_basis(basis):
            return HookOutcome(0, "")  # no config on disk and none approved at the base
    if refuses_locked_edit(target, config_path):
        return HookOutcome(2, "")
    if cfg_error is not None:
        return unchecked_outcome(target, cfg_error)
    basis = basis or basis_for(target, config)
    if is_excluded_under(basis) or not is_supported_source(target):
        return HookOutcome(0, "")
    return analyze_and_report(target, basis, block_rules=block_rules, file_rules=file_rules)


# Print The Config-Lock Refusal And Return True When The Edit Targets Locked Config
def refuses_locked_edit(target: Path, config_path: Path | None) -> bool:
    root = config_path.parent if config_path is not None else Path.cwd()
    if not (is_lock_enabled() and is_locked_config_path(target, root)):
        return False
    print(LOCK_REFUSAL.format(target=target), file=sys.stderr)
    return True


# Extract Target Path From Hook Payload (Claude, Cursor, And Antigravity Shapes)
def extract_hook_payload(raw_input: str) -> tuple[Path | None, bool]:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        return None, False
    if not isinstance(payload, dict):
        return None, False
    tool_call = payload.get("toolCall")
    sources = (
        tool_call.get("args") if isinstance(tool_call, dict) else None,
        payload.get("tool_input"),
        payload,
    )
    has_event = "hookEventName" in payload or "hook_event_name" in payload
    for source in sources:
        raw_path = first_payload_path(source)
        if raw_path is not None:
            return Path(raw_path), has_event
    return None, has_event


# First Non-Empty Path-Like String In A Payload Object
def first_payload_path(source: object) -> str | None:
    if not isinstance(source, dict):
        return None
    for key in PAYLOAD_PATH_KEYS:
        raw_path = source.get(key)
        if isinstance(raw_path, str) and raw_path.strip():
            return raw_path
    return None


# Emit Clean Hook Response: `{}`, Or `additionalContext` When There Is Non-Blocking Text
def finish_clean_hook(has_hook_event_name: bool, context: str = "") -> int:
    if not has_hook_event_name:
        return 0
    if not context:
        print("{}")
        return 0
    output = {"hookEventName": "PostToolUse", "additionalContext": context}
    print(json.dumps({"hookSpecificOutput": output}))
    return 0


# Existing Non-Declaration File
def is_hookable_file(target: Path) -> bool:
    return target.is_file() and not target.name.lower().endswith(".d.ts")


# Languages Topdown Can Parse (Including Svelte Components)
def is_supported_source(target: Path) -> bool:
    return spec_for_path(str(target)) is not None or is_svelte_path(str(target))


# Config Lock Environment Switch
def is_lock_enabled() -> bool:
    return os.environ.get("TOPDOWN_LOCK_CONFIGS", "").strip().lower() in LOCK_ENABLED_VALUES


# Root-Anchored Lock: topdown.toml Anywhere; Agent Docs, Cursor Rule, And Rule Dirs At Root
def is_locked_config_path(target_path: Path, root: Path) -> bool:
    if target_path.name.lower() == CONFIG_FILENAME:
        return True
    try:
        rel_parts = target_path.resolve().relative_to(root.resolve()).parts
    except (ValueError, OSError):
        return False
    lower_parts = tuple(part.lower() for part in rel_parts)
    if len(lower_parts) == 1 and lower_parts[0] in LOCKED_ROOT_FILES:
        return True
    if lower_parts == CURSOR_RULE_PARTS:
        return True
    return (
        len(lower_parts) >= 2
        and lower_parts[0] in LOCKED_RULE_DIRS
        and lower_parts[-1].endswith(".md")
    )


# True When The Base Approves A Config Or Marks A Deleted-Config Fail-Closed Run
def is_governed_basis(basis: HookBasis) -> bool:
    return basis.origin in APPROVED_ORIGINS or basis.base.ref is None
