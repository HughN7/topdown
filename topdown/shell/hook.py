"""`topdown hook`: PostToolUse enforcement with root-anchored TOPDOWN_LOCK_CONFIGS."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation, format_rule_label
from topdown.core.rules.registry import BlockRule, FileRule, evaluate_parsed_file
from topdown.core.specs import is_svelte_path, spec_for_path
from topdown.shell.runner import find_config_path, load_effective_config

MAX_VIOLATION_LINES = 15
MAX_OUTLINE_LINES = 25
LOCKED_ROOT_FILES = frozenset({"agents.md", "claude.md"})
LOCKED_RULE_DIRS = frozenset({"core", "languages", "zones"})
LOCK_ENABLED_VALUES = frozenset({"1", "true", "yes"})
CURSOR_RULE_PARTS = (".cursor", "rules", "topdown.mdc")
CONFIG_FILENAME = "topdown.toml"
OUTLINE_RULES = frozenset({"CANON-01", "LLM-08"})
BOUNDARY_RULE = "CANON-02"
PAYLOAD_PATH_KEYS = ("Path", "TargetFile", "AbsolutePath", "file_path", "path")


# [L0] Run The Hook: Exit 2 Blocks (Violations Or Config Lock), 0 Is Always Silent-Safe
def run_hook_payload(
    raw_input: str | None = None,
    *,
    always: bool = False,
    block_rules: Sequence[BlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
) -> int:
    if raw_input is None:
        raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    target, has_event = extract_hook_payload(raw_input)
    if target is None or not is_hookable_file(target):
        return finish_clean_hook(has_event)
    config_path = find_config_path(target.parent)
    if not always and config_path is None:
        return finish_clean_hook(has_event)
    root = config_path.parent if config_path is not None else Path.cwd()
    if is_lock_enabled() and is_locked_config_path(target, root):
        print(
            f"Topdown config lock (TOPDOWN_LOCK_CONFIGS=1): Refusing edit to '{target}'. "
            "Refactor source code instead of weakening rules/config; "
            "ask a human to approve rule changes.",
            file=sys.stderr,
        )
        return 2
    config, cfg_error = load_effective_config(target.parent, None)
    if cfg_error is not None:
        print(f"Topdown hook skipped ({target}): {cfg_error}", file=sys.stderr)
        return finish_clean_hook(has_event)
    rel_posix = relative_posix(target, config)
    if is_excluded(rel_posix, config) or not is_supported_source(target):
        return finish_clean_hook(has_event)
    code = analyze_and_report(target, config, rel_posix, rule_sets=(block_rules, file_rules))
    return finish_clean_hook(has_event) if code == 0 else code


# [L1] Parse Once, Evaluate Enabled Rules, And Print A Capped Report
def analyze_and_report(
    target: Path,
    config: TopdownConfig,
    rel_posix: str,
    *,
    rule_sets: tuple[Sequence[BlockRule] | None, Sequence[FileRule] | None],
) -> int:
    try:
        source = target.read_text(encoding="utf-8")
        parsed = build_parsed_file(source, rel_posix, str(target))
        if parsed.parse_errors:
            print(f"Topdown hook skipped ({target}): {parsed.parse_errors[0]}", file=sys.stderr)
            return 0
        found = evaluate_parsed_file(
            parsed, config, block_rules=rule_sets[0], file_rules=rule_sets[1]
        )
        violations = gate_violations(found, config)
        needs_outline = any(entry.rule in OUTLINE_RULES for entry in violations)
        outline_text = render_outline_block(parsed) if needs_outline else ""
    except Exception as exc:
        print(f"Topdown hook skipped ({target}): {exc}", file=sys.stderr)
        return 0
    if not violations:
        return 0
    body = format_violation_report(violations, outline_text)
    print(f"Topdown violations in {target}:\n{body}", file=sys.stderr)
    return 2


# [L2] Format Capped Hook Violation Report
def format_violation_report(violations: Sequence[Violation], outline_text: str) -> str:
    raw_lines = [
        f"{entry.path}:{entry.line}: {format_rule_label(entry.rule, entry.category)}"
        f" {entry.message}"
        for entry in violations
    ]
    omitted = len(raw_lines) - MAX_VIOLATION_LINES
    note = f"... (+{omitted} more violations omitted; run checker directly for full output)"
    body = "\n".join(cap_lines(raw_lines, MAX_VIOLATION_LINES, note))
    if not outline_text:
        return body
    outline_lines = outline_text.rstrip("\r\n").splitlines()
    capped = cap_lines(outline_lines, MAX_OUTLINE_LINES, "... (truncated)")
    return f"{body}\nModule outline:\n" + "\n".join(capped)


# [L3] Drop CANON-02 Findings Unless Boundaries Were Declared (pure_dirs or exhaustive_dirs)
def gate_violations(violations: Sequence[Violation], config: TopdownConfig) -> list[Violation]:
    boundaries = config.boundaries
    if bool(boundaries.pure_dirs) or boundaries.exhaustive_dirs:
        return list(violations)
    return [entry for entry in violations if entry.rule != BOUNDARY_RULE]


# [L3] Render The Module Outline Lazily (Lane C owns core/report/outline; avoids a cli cycle)
def render_outline_block(parsed: ParsedFile) -> str:
    try:
        from topdown.core.report.outline import render_outline_text
    except ImportError:
        return ""
    return render_outline_text(parsed)


# [L2] Extract Target Path From Hook Payload (Claude, Cursor, And Antigravity Shapes)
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
    has_event = "hookEventName" in payload
    for source in sources:
        raw_path = first_payload_path(source)
        if raw_path is not None:
            return Path(raw_path), has_event
    return None, has_event


# [L3] First Non-Empty Path-Like String In A Payload Object
def first_payload_path(source: object) -> str | None:
    if not isinstance(source, dict):
        return None
    for key in PAYLOAD_PATH_KEYS:
        raw_path = source.get(key)
        if isinstance(raw_path, str) and raw_path.strip():
            return raw_path
    return None


# [L3] Emit Clean Hook Response (`{}` For Hook-Event Payloads)
def finish_clean_hook(has_hook_event_name: bool) -> int:
    if has_hook_event_name:
        print("{}")
    return 0


# [L3] Existing Non-Declaration File
def is_hookable_file(target: Path) -> bool:
    return target.is_file() and not target.name.lower().endswith(".d.ts")


# [L3] Languages Topdown Can Parse (Including Svelte Components)
def is_supported_source(target: Path) -> bool:
    return spec_for_path(str(target)) is not None or is_svelte_path(str(target))


# [L3] Config Lock Environment Switch
def is_lock_enabled() -> bool:
    return os.environ.get("TOPDOWN_LOCK_CONFIGS", "").strip().lower() in LOCK_ENABLED_VALUES


# [L3] Root-Anchored Lock: topdown.toml Anywhere; Agent Docs, Cursor Rule, And Rule Dirs At Root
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


# [L3] POSIX Path Relative To The Governing Config Root (Absolute When Outside It)
def relative_posix(target: Path, config: TopdownConfig) -> str:
    try:
        return target.resolve().relative_to(Path(config.root_posix)).as_posix()
    except ValueError:
        return target.as_posix()


# [L3] True When A Path Sits Under One Of The Config's exclude_dirs
def is_excluded(rel_posix: str, config: TopdownConfig) -> bool:
    return any(
        rel_posix == prefix or rel_posix.startswith(f"{prefix}/") for prefix in config.exclude_dirs
    )


# [L3] Cap Output Lines
def cap_lines(lines: list[str], max_lines: int, overflow_line: str) -> list[str]:
    if len(lines) <= max_lines:
        return lines
    return [*lines[:max_lines], overflow_line]
