"""Built-in `topdown hook` subcommand for PostToolUse enforcement."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from engine.boundaries import (
    BoundaryConfig,
    check_file_boundaries,
    find_ancestor_config,
    is_inside_dirs,
    load_boundary_config,
)
from engine.models import format_rule_label
from engine.specs import is_svelte_path, spec_for_path

MAX_VIOLATION_LINES = 15
MAX_OUTLINE_LINES = 25
LOCKED_CONFIG_FILENAMES = frozenset({"topdown.toml", "agents.md", "claude.md"})
LOCKED_RULE_DIRS = frozenset({"core", "languages", "zones"})
LOCK_ENABLED_VALUES = frozenset({"1", "true", "yes"})
CURSOR_RULE_SUFFIX = (".cursor", "rules", "topdown.mdc")
OUTLINE_RULES = frozenset({"CANON-01", "LLM-08"})


# [L0] Run Built-In Hook CLI
def run_hook_cli(raw_args: list[str]) -> int:
    always = parse_hook_args(raw_args)
    if always is None:
        print("Usage: topdown hook [--always]", file=sys.stderr)
        return 2
    raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    target_path, has_hook_event_name = extract_hook_payload(raw_input)
    if target_path is None or not target_path.is_file() or target_path.name.lower().endswith(".d.ts"):
        return finish_clean_hook(has_hook_event_name)
    config_path = find_ancestor_config(target_path.parent)
    if not always and config_path is None:
        return finish_clean_hook(has_hook_event_name)
    if is_lock_enabled() and is_locked_config_path(target_path):
        print(
            f"Topdown config lock (TOPDOWN_LOCK_CONFIGS=1): Refusing edit to '{target_path}'. "
            "Refactor source code instead of weakening rules/config; ask a human to approve rule changes.",
            file=sys.stderr,
        )
        return 2
    boundary_cfg = None
    if config_path is not None:
        boundary_cfg, cfg_error = load_boundary_config(target_path.parent, config_path)
        if cfg_error is not None:
            print(f"Topdown hook skipped ({target_path}): {cfg_error}", file=sys.stderr)
            return finish_clean_hook(has_hook_event_name)
    if (
        boundary_cfg is not None
        and boundary_cfg.exclude_dirs
        and is_inside_dirs(target_path, boundary_cfg.root_dir, boundary_cfg.exclude_dirs)
    ):
        return finish_clean_hook(has_hook_event_name)
    if spec_for_path(str(target_path)) is None and not is_svelte_path(str(target_path)):
        return finish_clean_hook(has_hook_event_name)
    return analyze_and_report(target_path, boundary_cfg, has_hook_event_name)


# [L1] Analyze Supported File And Report
def analyze_and_report(
    target_path: Path,
    boundary_cfg: BoundaryConfig | None,
    has_hook_event_name: bool,
) -> int:
    try:
        from engine.analyzer import analyze_source, outline_source
        from engine.cli import format_engine_outline_text
        from engine.svelte import SvelteParseError
    except ImportError as exc:
        print(f"Topdown hook skipped ({target_path}): {exc}", file=sys.stderr)
        return finish_clean_hook(has_hook_event_name)
    try:
        source = target_path.read_text(encoding="utf-8")
        require_tier_tags = boundary_cfg.require_tier_tags if boundary_cfg is not None else True
        violations = analyze_source(source, str(target_path), require_tier_tags=require_tier_tags)
        if boundary_cfg is not None and (bool(boundary_cfg.pure_dirs) or boundary_cfg.exhaustive_dirs):
            violations = [*violations, *check_file_boundaries(source, target_path, boundary_cfg)]
        needs_outline = any(entry.rule in OUTLINE_RULES for entry in violations)
        outline_entries = outline_source(source, str(target_path)) if needs_outline else None
    except (ImportError, OSError, UnicodeDecodeError, SvelteParseError) as exc:
        print(f"Topdown hook skipped ({target_path}): {exc}", file=sys.stderr)
        return finish_clean_hook(has_hook_event_name)
    except Exception as exc:
        print(f"Topdown hook skipped ({target_path}): {exc}", file=sys.stderr)
        return finish_clean_hook(has_hook_event_name)
    if not violations:
        return finish_clean_hook(has_hook_event_name)
    outline_text = (
        format_engine_outline_text([{"path": str(target_path), "functions": outline_entries}])
        if outline_entries is not None
        else ""
    )
    body = format_violation_report(violations, outline_text)
    print(f"Topdown violations in {target_path}:\n{body}", file=sys.stderr)
    return 2


# [L2] Format Capped Hook Violation Report
def format_violation_report(violations: list[Any], outline_text: str) -> str:
    raw_lines = [
        f"{entry.path}:{entry.line}: {format_rule_label(entry.rule, getattr(entry, 'category', None))} {entry.message}"
        for entry in violations
    ]
    omitted = len(raw_lines) - MAX_VIOLATION_LINES
    overflow_note = f"... (+{omitted} more violations omitted; run checker directly for full output)"
    body = "\n".join(cap_lines(raw_lines, MAX_VIOLATION_LINES, overflow_note))
    if outline_text:
        capped_outline = cap_lines(outline_text.rstrip("\r\n").splitlines(), MAX_OUTLINE_LINES, "... (truncated)")
        body = f"{body}\nModule outline:\n" + "\n".join(capped_outline)
    return body


# [L3] Parse Hook CLI Arguments
def parse_hook_args(raw_args: list[str]) -> bool | None:
    always = False
    for token in raw_args:
        if token == "--always":
            always = True
        else:
            return None
    return always


# [L3] Extract Target Path From Hook Payload
def extract_hook_payload(raw_input: str) -> tuple[Path | None, bool]:
    if not raw_input.strip():
        return None, False
    try:
        payload = json.loads(raw_input)
    except json.JSONDecodeError:
        return None, False
    if not isinstance(payload, dict):
        return None, False
    has_hook_event_name = "hookEventName" in payload
    tool_input = payload.get("tool_input")
    tool_call = payload.get("toolCall")
    tool_args = tool_call.get("args") if isinstance(tool_call, dict) else None
    candidates = (
        tool_args.get("Path") if isinstance(tool_args, dict) else None,
        tool_args.get("TargetFile") if isinstance(tool_args, dict) else None,
        tool_args.get("AbsolutePath") if isinstance(tool_args, dict) else None,
        tool_args.get("file_path") if isinstance(tool_args, dict) else None,
        tool_args.get("path") if isinstance(tool_args, dict) else None,
        tool_input.get("file_path") if isinstance(tool_input, dict) else None,
        tool_input.get("path") if isinstance(tool_input, dict) else None,
        payload.get("file_path"),
        payload.get("path"),
    )
    for raw_path in candidates:
        if isinstance(raw_path, str) and raw_path.strip():
            return Path(raw_path), has_hook_event_name
    return None, has_hook_event_name


# [L3] Emit Clean Hook Response
def finish_clean_hook(has_hook_event_name: bool) -> int:
    if has_hook_event_name:
        print("{}")
    return 0


# [L3] Check Config Lock Environment
def is_lock_enabled() -> bool:
    return os.environ.get("TOPDOWN_LOCK_CONFIGS", "").strip().lower() in LOCK_ENABLED_VALUES


# [L3] Check Locked Config Path
def is_locked_config_path(target_path: Path) -> bool:
    if target_path.name.lower() in LOCKED_CONFIG_FILENAMES:
        return True
    lower_parts = tuple(part.lower() for part in target_path.parts)
    if len(lower_parts) >= 3 and lower_parts[-3:] == CURSOR_RULE_SUFFIX:
        return True
    if target_path.suffix.lower() != ".md":
        return False
    return any(part in LOCKED_RULE_DIRS for part in lower_parts)


# [L3] Cap Output Lines
def cap_lines(lines: list[str], max_lines: int, overflow_line: str) -> list[str]:
    if len(lines) <= max_lines:
        return lines
    return [*lines[:max_lines], overflow_line]
