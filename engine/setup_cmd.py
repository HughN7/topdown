"""Dual-scope harness installer (`topdown setup`) and uninstaller (`topdown uninstall`)."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from engine.assets import SKILL_NAMES, copy_skill_bundle
from engine.harness_configs import (
    SUPPORTED_AGENTS,
    HarnessTargets,
    JsonMap,
    parse_agent_tokens,
    resolve_harness_targets,
    sync_hook_json_file,
    validate_json_targets,
)
from engine.managed_docs import (
    build_cursor_rule_mdc,
    locate_managed_block_span,
    remove_managed_agents_block,
)
from engine.prompts import ask_checkbox, ask_confirm, ask_select, is_interactive_tty

SETUP_USAGE = (
    "Usage: topdown setup [dir] [--scope local|global] "
    "[--agent antigravity|claude|cursor|generic|all] [--no-hooks] [--no-skills] "
    "[--uninstall] [--dry-run] [--yes] [--json] [--home <dir>]"
)
UNINSTALL_USAGE = (
    "Usage: topdown uninstall [dir] [--scope local|global|all] "
    "[--agent antigravity|claude|cursor|generic|all] [--keep-agents-block] "
    "[--remove-config] [--dry-run] [--yes] [--json] [--home <dir>]"
)
AGENT_CHOICES: tuple[tuple[str, str], ...] = (
    ("antigravity", "Antigravity"),
    ("claude", "Claude Code"),
    ("cursor", "Cursor"),
    ("generic", "Generic AGENTS.md (skills only)"),
)
UNINSTALL_CLI_NOTE = "To remove the CLI itself, run: uv tool uninstall topdown-arch"
GENERIC_HOOK_NOTE = (
    "Generic AGENTS.md has no standard hook config; wire 'topdown hook' into your harness PostToolUse hook manually."
)


@dataclass(frozen=True)
class SetupOptions:
    """Validated options for `topdown setup` and `topdown uninstall`."""

    target_dir: Path
    scope: str | None
    agents: tuple[str, ...]
    install_hooks: bool
    install_skills: bool
    uninstall: bool
    dry_run: bool
    yes: bool
    as_json: bool
    home_dir: Path
    keep_agents_block: bool = False
    remove_config: bool = False
    full_uninstall: bool = False


# [L0]
def run_setup_cli(raw_args: list[str]) -> int:
    """CLI entrypoint for `topdown setup`."""
    parsed, parse_err = parse_setup_args(raw_args, uninstall_mode=False)
    if parse_err is not None or parsed is None:
        print(parse_err or SETUP_USAGE, file=sys.stderr)
        return 2
    if not parsed.target_dir.exists() or not parsed.target_dir.is_dir():
        print(f"Directory not found: {parsed.target_dir}", file=sys.stderr)
        return 2
    if not parsed.install_hooks and not parsed.install_skills:
        print("Cannot combine --no-hooks and --no-skills: nothing to do.", file=sys.stderr)
        return 2
    resolved, mode_err = resolve_execution_options(parsed)
    if mode_err is not None:
        print(mode_err, file=sys.stderr)
        return 2
    if resolved is None:
        return 0
    manifest, exec_err = execute_setup(resolved)
    if exec_err is not None or manifest is None:
        print(exec_err or "Setup failed.", file=sys.stderr)
        return 2
    print(json.dumps(manifest, indent=2) if resolved.as_json else format_setup_text(manifest))
    return 0


# [L0]
def run_uninstall_cli(raw_args: list[str]) -> int:
    """CLI entrypoint for `topdown uninstall`."""
    parsed, parse_err = parse_setup_args(raw_args, uninstall_mode=True)
    if parse_err is not None or parsed is None:
        print(parse_err or UNINSTALL_USAGE, file=sys.stderr)
        return 2
    if not parsed.target_dir.exists() or not parsed.target_dir.is_dir():
        print(f"Directory not found: {parsed.target_dir}", file=sys.stderr)
        return 2
    resolved, mode_err = resolve_execution_options(parsed)
    if mode_err is not None:
        print(mode_err, file=sys.stderr)
        return 2
    if resolved is None:
        return 0
    manifest, exec_err = execute_setup(resolved)
    if exec_err is not None or manifest is None:
        print(exec_err or "Uninstall failed.", file=sys.stderr)
        return 2
    print(json.dumps(manifest, indent=2) if resolved.as_json else format_setup_text(manifest))
    return 0


# [L1]
def resolve_execution_options(options: SetupOptions) -> tuple[SetupOptions | None, str | None]:
    """Resolve interactive prompts or enforce non-interactive safety guards."""
    repo_root = options.target_dir.resolve()
    has_explicit_agent = bool(options.agents)
    has_explicit_scope = options.scope is not None
    can_prompt = (
        not options.yes
        and not options.dry_run
        and not has_explicit_agent
        and not has_explicit_scope
        and not options.as_json
        and is_interactive_tty()
    )
    if can_prompt:
        chosen = (
            prompt_interactive_uninstall(options, repo_root)
            if options.uninstall
            else prompt_interactive_setup(options, repo_root)
        )
        return chosen, None
    if options.uninstall:
        if not options.dry_run and not options.yes and not has_explicit_agent and not has_explicit_scope:
            return None, "Non-interactive uninstall requires --yes or explicit --agent/--scope."
        scope = options.scope or ("all" if options.full_uninstall else "local")
        default_agents = (
            SUPPORTED_AGENTS
            if options.full_uninstall
            else (detect_harnesses(repo_root, options.home_dir) or ("antigravity",))
        )
        return replace(options, target_dir=repo_root, scope=scope, agents=options.agents or default_agents), None
    if not options.dry_run and not options.yes and not has_explicit_agent:
        return None, "Non-interactive setup requires --agent <name> or --yes."
    scope = options.scope or "local"
    agents = options.agents or (detect_harnesses(repo_root, options.home_dir) or ("antigravity",))
    return replace(options, target_dir=repo_root, scope=scope, agents=agents), None


# [L1]
def execute_setup(
    options: SetupOptions,
    *,
    recommended_packs: tuple[str, ...] = ("core/base.md",),
) -> tuple[JsonMap | None, str | None]:
    """Pre-validate all targets and apply or preview setup/uninstall operations."""
    repo_root = options.target_dir.resolve()
    effective_scope = options.scope or ("all" if options.uninstall and options.full_uninstall else "local")
    scopes = ("local", "global") if effective_scope == "all" else (effective_scope,)
    default_agents = (
        SUPPORTED_AGENTS
        if options.uninstall and options.full_uninstall
        else (detect_harnesses(repo_root, options.home_dir) or ("antigravity",))
    )
    effective_agents = options.agents or default_agents
    targets_list = [
        resolve_harness_targets(agent, scope_name, repo_root=repo_root, home_dir=options.home_dir)
        for scope_name in scopes
        for agent in effective_agents
    ]
    validation_err = prevalidate_setup_targets(options, targets_list, repo_root)
    if validation_err is not None:
        return None, validation_err
    actions, notes = apply_harness_targets(options, targets_list, recommended_packs=recommended_packs)
    if options.uninstall and options.full_uninstall:
        actions.extend(apply_full_uninstall_extras(options, repo_root))
        notes.append(UNINSTALL_CLI_NOTE)
    return (
        {
            "scope": effective_scope,
            "agents": list(effective_agents),
            "dry_run": options.dry_run,
            "uninstall": options.uninstall,
            "actions": actions,
            "notes": notes,
        },
        None,
    )


# [L2]
def prompt_interactive_setup(options: SetupOptions, repo_root: Path) -> SetupOptions | None:
    """Run interactive TTY prompts for harness selection, scope, hooks, and skills."""
    detected = detect_harnesses(repo_root, options.home_dir) or ("antigravity",)
    selected_agents = ask_checkbox("Select harnesses to configure:", AGENT_CHOICES, defaults=detected)
    if selected_agents is None or not selected_agents:
        print("Setup cancelled; no changes made.")
        return None
    print(
        "Global hooks stay silent in repositories without topdown.toml; "
        "you can re-run topdown setup anytime to add global or local targets."
    )
    scope_choices = (("local", f"Project local ({repo_root})"), ("global", f"User global ({options.home_dir})"))
    selected_scope = ask_select("Select installation scope:", scope_choices, default="local")
    if selected_scope is None:
        print("Setup cancelled; no changes made.")
        return None
    install_hooks = ask_confirm("Install Topdown PostToolUse hooks?", default=True) if options.install_hooks else False
    if install_hooks is None:
        print("Setup cancelled; no changes made.")
        return None
    install_skills = (
        ask_confirm("Install Topdown skills (topdown, topdown-review)?", default=True)
        if options.install_skills
        else False
    )
    if install_skills is None or (not install_hooks and not install_skills):
        print("Setup cancelled; no changes made.")
        return None
    return replace(
        options,
        target_dir=repo_root,
        scope=selected_scope,
        agents=selected_agents,
        install_hooks=install_hooks,
        install_skills=install_skills,
    )


# [L2]
def prompt_interactive_uninstall(options: SetupOptions, repo_root: Path) -> SetupOptions | None:
    """Run interactive TTY prompts for uninstall scope, harnesses, and confirmation."""
    scope_choices = (
        ("all", "All (local + global)"),
        ("local", f"Project local ({repo_root})"),
        ("global", f"User global ({options.home_dir})"),
    )
    selected_scope = ask_select("Select uninstall scope:", scope_choices, default="all")
    if selected_scope is None:
        print("Uninstall cancelled; no changes made.")
        return None
    selected_agents = ask_checkbox("Select harnesses to uninstall:", AGENT_CHOICES, defaults=SUPPORTED_AGENTS)
    if selected_agents is None or not selected_agents:
        print("Uninstall cancelled; no changes made.")
        return None
    confirmed = ask_confirm(
        f"Remove Topdown hooks/skills for {', '.join(selected_agents)} ({selected_scope})?",
        default=False,
    )
    if not confirmed:
        print("Uninstall cancelled; no changes made.")
        return None
    return replace(options, target_dir=repo_root, scope=selected_scope, agents=selected_agents)


# [L2]
def prevalidate_setup_targets(
    options: SetupOptions,
    targets_list: list[HarnessTargets],
    repo_root: Path,
) -> str | None:
    """Validate all target JSON files and managed doc markers before any writes."""
    json_targets: list[tuple[str, Path]] = []
    seen_paths: set[Path] = set()
    for target in targets_list:
        if options.install_hooks and target.hooks_path is not None and target.hooks_path not in seen_paths:
            seen_paths.add(target.hooks_path)
            json_targets.append((target.agent, target.hooks_path))
    json_err = validate_json_targets(json_targets)
    if json_err is not None:
        return json_err
    if not (options.uninstall and options.full_uninstall and not options.keep_agents_block):
        return None
    for doc_name in ("AGENTS.md", "CLAUDE.md"):
        doc_path = repo_root / doc_name
        if not doc_path.is_file():
            continue
        try:
            locate_managed_block_span(doc_path.read_text(encoding="utf-8"))
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            return f"Invalid managed block in {doc_path}: {exc}"
    return None


# [L2]
def apply_harness_targets(
    options: SetupOptions,
    targets_list: list[HarnessTargets],
    *,
    recommended_packs: tuple[str, ...],
) -> tuple[list[JsonMap], list[str]]:
    """Apply or preview hook configs, skill bundles, and Cursor rules deduplicated by path."""
    actions: list[JsonMap] = []
    notes: list[str] = []
    seen_hooks: set[Path] = set()
    seen_skills: set[Path] = set()
    seen_rules: set[Path] = set()
    for target in targets_list:
        if options.install_hooks and target.hooks_path is not None and target.hooks_path not in seen_hooks:
            seen_hooks.add(target.hooks_path)
            hook_status = sync_hook_json_file(
                target.agent, target.hooks_path, uninstall=options.uninstall, dry_run=options.dry_run
            )
            actions.append(
                {"agent": target.agent, "scope": target.scope, "kind": "hooks", "path": str(target.hooks_path), "status": hook_status}
            )
        if options.install_skills and target.skills_dir not in seen_skills:
            seen_skills.add(target.skills_dir)
            actions.extend(sync_skill_directory(target, uninstall=options.uninstall, dry_run=options.dry_run))
        if target.cursor_rule_path is not None and target.cursor_rule_path not in seen_rules:
            seen_rules.add(target.cursor_rule_path)
            rule_status = sync_cursor_rule_file(
                target.cursor_rule_path,
                build_cursor_rule_mdc(recommended_packs),
                uninstall=options.uninstall,
                dry_run=options.dry_run,
            )
            actions.append(
                {"agent": target.agent, "scope": target.scope, "kind": "rule", "path": str(target.cursor_rule_path), "status": rule_status}
            )
    if any(target.agent == "generic" for target in targets_list) and options.install_hooks and not options.uninstall:
        notes.append(GENERIC_HOOK_NOTE)
    return actions, notes


# [L2]
def apply_full_uninstall_extras(options: SetupOptions, repo_root: Path) -> list[JsonMap]:
    """Remove managed doc blocks and optional `topdown.toml` during full uninstall."""
    actions: list[JsonMap] = []
    doc_names = () if options.keep_agents_block else ("AGENTS.md", "CLAUDE.md")
    for doc_name in doc_names:
        doc_path = repo_root / doc_name
        if not doc_path.is_file():
            continue
        doc_status = remove_managed_agents_block(doc_path, dry_run=options.dry_run)
        actions.append(
            {"agent": "topdown", "scope": "local", "kind": "managed_doc", "path": str(doc_path), "status": doc_status}
        )
    toml_path = repo_root / "topdown.toml"
    if options.remove_config and toml_path.is_file():
        cfg_status = "would_remove" if options.dry_run else "removed"
        if not options.dry_run:
            toml_path.unlink()
        actions.append(
            {"agent": "topdown", "scope": "local", "kind": "config", "path": str(toml_path), "status": cfg_status}
        )
    return actions


# [L2]
def parse_setup_args(raw_args: list[str], *, uninstall_mode: bool) -> tuple[SetupOptions | None, str | None]:
    """Parse CLI arguments for `topdown setup` and `topdown uninstall`."""
    usage = UNINSTALL_USAGE if uninstall_mode else SETUP_USAGE
    allowed_flags = (
        {"--keep-agents-block", "--remove-config", "--dry-run", "--yes", "--json"}
        if uninstall_mode
        else {"--no-hooks", "--no-skills", "--uninstall", "--dry-run", "--yes", "--json"}
    )
    expanded_args: list[str] = []
    for token in raw_args:
        if token.startswith(("--scope=", "--agent=", "--home=")):
            expanded_args.extend(token.split("=", 1))
        else:
            expanded_args.append(token)
    values: dict[str, str] = {}
    raw_agents: list[str] = []
    flags: set[str] = set()
    positional: list[str] = []
    idx = 0
    while idx < len(expanded_args):
        token = expanded_args[idx]
        if token in {"--scope", "--home"} and idx + 1 < len(expanded_args):
            values[token] = expanded_args[idx + 1]
            idx += 2
            continue
        if token == "--agent" and idx + 1 < len(expanded_args):
            raw_agents.append(expanded_args[idx + 1])
            idx += 2
            continue
        if token in allowed_flags:
            flags.add(token)
            idx += 1
            continue
        if token.startswith("-"):
            return None, usage
        positional.append(token)
        idx += 1
    if len(positional) > 1:
        return None, usage
    scope = values.get("--scope")
    uninstall = uninstall_mode or ("--uninstall" in flags)
    valid_scopes = {"local", "global", "all"} if uninstall else {"local", "global"}
    if scope is not None and scope not in valid_scopes:
        return None, f"Invalid --scope value: {scope}"
    parsed_agents: list[str] = []
    for raw_agent in raw_agents:
        tokens = parse_agent_tokens(raw_agent)
        if tokens is None:
            return None, f"Unsupported agent value: {raw_agent}"
        parsed_agents.extend(tokens)
    explicit_home = Path(values["--home"]) if "--home" in values else None
    return (
        SetupOptions(
            target_dir=Path(positional[0]) if positional else Path("."),
            scope=scope,
            agents=tuple(dict.fromkeys(parsed_agents)),
            install_hooks="--no-hooks" not in flags,
            install_skills="--no-skills" not in flags,
            uninstall=uninstall,
            dry_run="--dry-run" in flags,
            yes="--yes" in flags,
            as_json="--json" in flags,
            home_dir=resolve_home_dir(explicit_home),
            keep_agents_block="--keep-agents-block" in flags,
            remove_config="--remove-config" in flags,
            full_uninstall=uninstall_mode,
        ),
        None,
    )


# [L3]
def resolve_home_dir(explicit_home: Path | None) -> Path:
    """Resolve user home directory from `--home`, `TOPDOWN_HOME`, or `Path.home()`."""
    if explicit_home is not None:
        return explicit_home.resolve()
    env_home = os.environ.get("TOPDOWN_HOME", "").strip()
    if env_home:
        return Path(env_home).resolve()
    return Path.home()


# [L3]
def detect_harnesses(repo_root: Path, home_dir: Path) -> tuple[str, ...]:
    """Detect harness markers in `repo_root` or `home_dir`."""
    detected: list[str] = []
    if (repo_root / ".agents").exists() or (home_dir / ".gemini").exists():
        detected.append("antigravity")
    if (repo_root / ".claude").exists() or (repo_root / "CLAUDE.md").exists() or (home_dir / ".claude").exists():
        detected.append("claude")
    if (repo_root / ".cursor").exists() or (repo_root / ".cursorrules").exists() or (home_dir / ".cursor").exists():
        detected.append("cursor")
    return tuple(detected)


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
