"""Setup/uninstall option model, validation, detection, and manifest formatting helpers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from topdown.shell.harness_configs import (
    SUPPORTED_AGENTS,
    HarnessTargets,
    JsonMap,
    topdown_path_warning,
)
from topdown.shell.managed_docs import (
    build_antigravity_audit_rule,
    build_cursor_rule_mdc,
    locate_managed_block_span,
)
from topdown.shell.opencode_plugin import build_opencode_plugin

GENERIC_HOOK_NOTE = (
    "Generic AGENTS.md has no standard hook config; wire 'topdown hook' into your "
    "harness PostToolUse hook manually."
)


@dataclass(frozen=True)
class SetupOptions:
    """Options for `topdown setup` / `topdown uninstall` (the typer layer builds this)."""

    target_dir: Path
    home_dir: Path
    scope: str | None = None
    agents: tuple[str, ...] = ()
    install_hooks: bool = True
    install_skills: bool = True
    install_digest: bool = True
    uninstall: bool = False
    dry_run: bool = False
    yes: bool = False
    as_json: bool = False
    keep_agents_block: bool = False
    remove_config: bool = False
    full_uninstall: bool = False
    tier_tags: bool | None = None  # Deprecated no-op: prints notice when passed on CLI
    loop_names: bool | None = None  # None leaves allow_loop_index_names alone
    config_edits: tuple[tuple[str, object], ...] = ()  # (key, value) answers setup writes


# Validate Option Values Before Any Prompt Or Write
def validate_setup_options(options: SetupOptions) -> str | None:
    if not options.target_dir.is_dir():
        return f"Directory not found: {options.target_dir}"
    valid_scopes = {"local", "global", "all"} if options.uninstall else {"local", "global"}
    if options.scope is not None and options.scope not in valid_scopes:
        return f"Invalid --scope value: {options.scope}"
    unknown = [agent for agent in options.agents if agent not in SUPPORTED_AGENTS]
    if unknown:
        return f"Unsupported agent value: {', '.join(unknown)}"
    return None


# Refuse Mutations That Were Neither Confirmed Nor Explicitly Targeted
def non_interactive_guard(options: SetupOptions, *, explicit: bool) -> str | None:
    if options.dry_run or options.yes or options.agents:
        return None
    if options.uninstall:
        return (
            None
            if explicit
            else "Non-interactive uninstall requires --yes or explicit --agent/--scope."
        )
    return "Non-interactive setup requires --agent <name> or --yes."


# Resolve The User Home From --home, TOPDOWN_HOME, Or Path.home()
def resolve_home_dir(explicit_home: Path | None) -> Path:
    if explicit_home is not None:
        return explicit_home.resolve()
    env_home = os.environ.get("TOPDOWN_HOME", "").strip()
    return Path(env_home).resolve() if env_home else Path.home()


# Detect Harness Markers In The Repo (And Optionally The Home Directory)
def detect_harnesses(
    repo_root: Path, home_dir: Path, *, include_home: bool = True
) -> tuple[str, ...]:
    local_markers: dict[str, tuple[Path, ...]] = {
        "antigravity": (repo_root / ".agents",),
        "claude": (repo_root / ".claude", repo_root / "CLAUDE.md"),
        "cursor": (repo_root / ".cursor", repo_root / ".cursorrules"),
        "opencode": (
            repo_root / ".opencode",
            repo_root / "opencode.json",
            repo_root / "opencode.jsonc",
        ),
    }
    home_markers: dict[str, tuple[Path, ...]] = {
        "antigravity": (home_dir / ".gemini",),
        "claude": (home_dir / ".claude",),
        "cursor": (home_dir / ".cursor",),
        "opencode": (home_dir / ".config" / "opencode",),
    }
    found: list[str] = []
    for agent, paths in local_markers.items():
        candidates = (*paths, *home_markers[agent]) if include_home else paths
        if any(marker.exists() for marker in candidates):
            found.append(agent)
    return tuple(found)


# Files Whose Whole Text Topdown Owns For One Target: (Kind, Path, Content)
def owned_texts(
    options: SetupOptions, target: HarnessTargets, packs: tuple[str, ...]
) -> list[tuple[str, Path, str]]:
    texts: list[tuple[str, Path, str]] = []
    if options.install_hooks and target.plugin_path is not None:
        plugin = build_opencode_plugin(digest=options.install_digest)
        texts.append(("plugin", target.plugin_path, plugin))
    if options.install_skills and target.audit_rule_path is not None:
        texts.append(("rule", target.audit_rule_path, build_antigravity_audit_rule()))
    if target.cursor_rule_path is not None:
        texts.append(("rule", target.cursor_rule_path, build_cursor_rule_mdc(packs)))
    return texts


# One Setup Action Row For A Harness Target
def action_row(target: HarnessTargets, kind: str, path: Path, *, status: str) -> JsonMap:
    return {
        "agent": target.agent,
        "scope": target.scope,
        "kind": kind,
        "path": str(path),
        "status": status,
    }


# One Action Row For Repo-Level (Non-Harness) Uninstall Work
def topdown_row(kind: str, path: Path, status: str) -> JsonMap:
    return {"agent": "topdown", "scope": "local", "kind": kind, "path": str(path), "status": status}


# Notes About Generic Harnesses And A Missing `topdown` Binary
def build_setup_notes(options: SetupOptions, targets: list[HarnessTargets]) -> list[str]:
    notes: list[str] = []
    if options.uninstall or not options.install_hooks:
        return notes
    if any(target.agent == "generic" for target in targets):
        notes.append(GENERIC_HOOK_NOTE)
    warning = topdown_path_warning()
    if warning is not None:
        notes.append(warning)
    return notes


# Human-Readable Summary For Setup Or Uninstall Manifests
def format_setup_text(manifest: JsonMap) -> str:
    mode = "uninstall" if manifest.get("uninstall") else "setup"
    dry_suffix = " (dry-run)" if manifest.get("dry_run") else ""
    agents = manifest.get("agents")
    agents_str = ", ".join(agents) if isinstance(agents, list) else ""
    lines = [f"Topdown {mode}{dry_suffix} [scope={manifest.get('scope')}, agents={agents_str}]"]
    raw_actions = manifest.get("actions")
    for entry in raw_actions if isinstance(raw_actions, list) else []:
        if isinstance(entry, dict):
            lines.append(
                f"  - {entry.get('agent')}/{entry.get('scope')} {entry.get('kind')}: "
                f"{entry.get('path')} -> {entry.get('status')}"
            )
    raw_notes = manifest.get("notes")
    lines.extend(f"Note: {note}" for note in (raw_notes if isinstance(raw_notes, list) else []))
    return "\n".join(lines)


# Corrupted Managed-Block Message For An Existing Doc, If Any
def managed_marker_error(doc_path: Path) -> str | None:
    if not doc_path.is_file():
        return None
    try:
        locate_managed_block_span(doc_path.read_text(encoding="utf-8"))
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return f"Invalid managed block in {doc_path}: {exc}"
    return None
