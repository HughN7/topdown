"""Dual-scope harness installer (`topdown setup`) and uninstaller (`topdown uninstall`)."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

from topdown.shell.config_editor import run_editor
from topdown.shell.harness_configs import (
    SUPPORTED_AGENTS,
    HarnessTargets,
    JsonMap,
    resolve_harness_targets,
    sync_hook_json_file,
    sync_skill_directory,
    sync_text_file,
    validate_json_targets,
)
from topdown.shell.hook import is_lock_enabled
from topdown.shell.init_propose import setup_summary_lines
from topdown.shell.init_toml import (
    apply_loop_names_file,
    apply_tier_tags_file,
    threshold_toml_error,
    tier_tags_toml_error,
)
from topdown.shell.managed_docs import (
    remove_managed_agents_block,
)
from topdown.shell.onboard_report import emit_onboard
from topdown.shell.prompts import ask_confirm, is_interactive_tty
from topdown.shell.setup_config import apply_config_edits, config_edits_error
from topdown.shell.setup_prompts import prompt_interactive_setup, prompt_interactive_uninstall
from topdown.shell.setup_support import (
    SetupOptions,
    action_row,
    build_setup_notes,
    detect_harnesses,
    format_setup_text,
    managed_marker_error,
    non_interactive_guard,
    owned_texts,
    resolve_home_dir,
    topdown_row,
    validate_setup_options,
)
from topdown.shell.tier_tag_notice import tier_tag_default_notice

UNINSTALL_CLI_NOTE = "To remove the CLI itself, run: uv tool uninstall topdown-arch"
SETTINGS_OFFER = "Change any other setting now?"
__all__ = ["SetupOptions", "execute_setup", "resolve_home_dir", "run_setup", "run_uninstall"]


# [L0] Entry Point For `topdown setup`
def run_setup(options: SetupOptions) -> int:
    if not options.install_hooks and not options.install_skills:
        print("Cannot combine --no-hooks and --no-skills: nothing to do.", file=sys.stderr)
        return 2
    return run_resolved_options(replace(options, uninstall=False, full_uninstall=False))


# [L0] Entry Point For `topdown uninstall`
def run_uninstall(options: SetupOptions) -> int:
    return run_resolved_options(replace(options, uninstall=True, full_uninstall=True))


# [L1] Validate, Resolve Prompts, Execute, And Print
def run_resolved_options(options: SetupOptions) -> int:
    validation_err = validate_setup_options(options)
    if validation_err is not None:
        print(validation_err, file=sys.stderr)
        return 2
    onboarding = not options.uninstall and asks_questions(options)
    resolved, mode_err = resolve_execution_options(options)
    if mode_err is not None:
        print(mode_err, file=sys.stderr)
        return 2
    if resolved is None:
        return 0
    manifest, exec_err = execute_setup(resolved)
    if exec_err is not None or manifest is None:
        print(exec_err or "Setup failed.", file=sys.stderr)
        return 2
    print(setup_report(manifest, resolved))
    config_lines = changed_config_lines(manifest, resolved)
    if config_lines:
        print("\n".join(config_lines))
    if not resolved.uninstall:
        emit_onboard(resolved.target_dir, as_json=resolved.as_json)
    if onboarding:
        offer_settings_menu(resolved.target_dir)
    return 0


# [L2] After Interactive Onboarding Only: One Default-No Question, Then The Settings Menu On Yes
def offer_settings_menu(repo_root: Path) -> None:
    if is_lock_enabled() or not is_interactive_tty():
        return
    if not ask_confirm(SETTINGS_OFFER, default=False):
        return
    toml_path = repo_root / "topdown.toml"
    run_editor(toml_path if toml_path.is_file() else None)


# [L2] One Line Naming The Keys Interactive Answers Changed In topdown.toml, Else No Line
def changed_config_lines(manifest: JsonMap, options: SetupOptions) -> list[str]:
    if not config_written(manifest) or not options.config_edits:
        return []
    keys = ", ".join(key for key, _ in options.config_edits)
    return [f"Changed topdown.toml: {keys}. Hooks use these once a human approves the config."]


# [L2] Text Or JSON Report; A Setup (Not Uninstall) Text Report Ends With init's Coverage Block
def setup_report(manifest: JsonMap, options: SetupOptions) -> str:
    if options.as_json:
        return json.dumps(manifest, indent=2)
    if options.uninstall:
        return format_setup_text(manifest)
    summary = setup_summary_lines(options.target_dir.resolve(), config_written(manifest))
    notice = tier_tag_default_notice(options.target_dir)
    return "\n".join([format_setup_text(manifest), *summary, *([notice] if notice else [])])


# [L3] True When This Run Created Or Updated topdown.toml (A Dry Run Writes Nothing)
def config_written(manifest: JsonMap) -> bool:
    rows = manifest.get("actions")
    return isinstance(rows, list) and any(
        isinstance(row, dict)
        and row.get("kind") == "config"
        and row.get("status") in {"created", "updated"}
        for row in rows
    )


# [L2] Resolve Interactive Prompts Or Enforce Non-Interactive Safety Guards
def resolve_execution_options(options: SetupOptions) -> tuple[SetupOptions | None, str | None]:
    repo_root = options.target_dir.resolve()
    if asks_questions(options):
        prompt = prompt_interactive_uninstall if options.uninstall else prompt_interactive_setup
        return prompt(options, repo_root), None
    explicit = bool(options.agents) or options.scope is not None
    guard_err = non_interactive_guard(options, explicit=explicit)
    if guard_err is not None:
        return None, guard_err
    scope, agents = _scope_and_agents(options, repo_root, full=options.full_uninstall)
    return replace(options, target_dir=repo_root, scope=scope, agents=agents), None


# [L3] True When The Run Asks Questions On A Terminal (No Answer Flags Given, Real TTY On Both Ends)
def asks_questions(options: SetupOptions) -> bool:
    explicit = bool(options.agents) or options.scope is not None
    answered = options.yes or options.dry_run or options.as_json or explicit
    return not answered and is_interactive_tty()


# [L2] Pre-Validate Every Target, Then Apply Or Preview Setup/Uninstall
def execute_setup(
    options: SetupOptions, *, recommended_packs: tuple[str, ...] = ("core/base.md",)
) -> tuple[JsonMap | None, str | None]:
    repo_root = options.target_dir.resolve()
    full = options.uninstall and options.full_uninstall
    scope, agents = _scope_and_agents(options, repo_root, full=full)
    scopes = ("local", "global") if scope == "all" else (scope,)
    include_extras = full and scope in {"local", "all"} and set(agents) == set(SUPPORTED_AGENTS)
    targets: list[HarnessTargets] = []
    for name in scopes:
        for agent in agents:
            targets.append(
                resolve_harness_targets(agent, name, repo_root=repo_root, home_dir=options.home_dir)
            )
    validation_err = prevalidate_setup_targets(
        options, targets, repo_root, validate_local_docs=include_extras
    )
    validation_err = validation_err or tier_tags_error(options, repo_root)
    validation_err = validation_err or loop_names_error(options, repo_root)
    validation_err = validation_err or config_error(options, repo_root)
    if validation_err is not None:
        return None, validation_err
    actions, notes = apply_harness_targets(options, targets, recommended_packs)
    config_rows = (
        config_edits_row(options, repo_root),
        tier_tags_row(options, repo_root),
        loop_names_row(options, repo_root),
    )
    for config_row in config_rows:
        if config_row is not None:
            actions.append(config_row)
    if include_extras:
        actions.extend(apply_full_uninstall_extras(options, repo_root))
        notes.append(UNINSTALL_CLI_NOTE)
    manifest: JsonMap = {
        "scope": scope,
        "agents": list(agents),
        "dry_run": options.dry_run,
        "uninstall": options.uninstall,
        "actions": actions,
        "notes": notes,
    }
    return manifest, None


# [L3] Pre-Validate Harness JSON Files And Managed Doc Markers
def prevalidate_setup_targets(
    options: SetupOptions,
    targets: list[HarnessTargets],
    repo_root: Path,
    *,
    validate_local_docs: bool,
) -> str | None:
    seen: dict[Path, str] = {}
    for target in targets:
        if options.install_hooks and target.hooks_path is not None:
            seen.setdefault(target.hooks_path, target.agent)
    json_err = validate_json_targets([(agent, path) for path, agent in seen.items()])
    if json_err is not None or not (validate_local_docs and not options.keep_agents_block):
        return json_err
    for doc_path in (repo_root / "AGENTS.md", repo_root / "CLAUDE.md"):
        marker_err = managed_marker_error(doc_path)
        if marker_err is not None:
            return marker_err
    return None


# [L3] Apply Or Preview Hook Configs, Skill Bundles, And Cursor Rules (Deduped By Path)
def apply_harness_targets(
    options: SetupOptions, targets: list[HarnessTargets], recommended_packs: tuple[str, ...]
) -> tuple[list[JsonMap], list[str]]:
    actions: list[JsonMap] = []
    seen: set[Path] = set()
    uninstall, dry_run = options.uninstall, options.dry_run
    for target in targets:
        hooks_path = target.hooks_path
        if options.install_hooks and hooks_path is not None and hooks_path not in seen:
            seen.add(hooks_path)
            status = sync_hook_json_file(
                target.agent,
                hooks_path,
                uninstall=uninstall,
                dry_run=dry_run,
                digest=options.install_digest,
            )
            actions.append(action_row(target, "hooks", hooks_path, status=status))
        if options.install_skills and target.skills_dir not in seen:
            seen.add(target.skills_dir)
            actions.extend(sync_skill_directory(target, uninstall=uninstall, dry_run=dry_run))
        for kind, path, content in owned_texts(options, target, recommended_packs):
            status = sync_text_file(path, content, uninstall=uninstall, dry_run=dry_run)
            actions.append(action_row(target, kind, path, status=status))
    return actions, build_setup_notes(options, targets)


# [L3] Remove Managed Doc Blocks And Optional topdown.toml During Full Uninstall
def apply_full_uninstall_extras(options: SetupOptions, repo_root: Path) -> list[JsonMap]:
    actions: list[JsonMap] = []
    doc_names = () if options.keep_agents_block else ("AGENTS.md", "CLAUDE.md")
    for doc_name in doc_names:
        doc_path = repo_root / doc_name
        if doc_path.is_file():
            status = remove_managed_agents_block(doc_path, dry_run=options.dry_run)
            actions.append(topdown_row("managed_doc", doc_path, status))
    toml_path = repo_root / "topdown.toml"
    if options.remove_config and toml_path.is_file():
        if not options.dry_run:
            toml_path.unlink()
        status = "would_remove" if options.dry_run else "removed"
        actions.append(topdown_row("config", toml_path, status))
    return actions


# [L3] Topdown.toml Action Row For The Interactive Answers (None When Nothing Was Answered)
def config_edits_row(options: SetupOptions, repo_root: Path) -> JsonMap | None:
    if options.uninstall or not options.config_edits:
        return None
    toml_path = repo_root / "topdown.toml"
    status = apply_config_edits(toml_path, options.config_edits, dry_run=options.dry_run)
    return topdown_row("config", toml_path, status)


# [L3] Error When The Interactive Answers Cannot Be Written To The Existing topdown.toml
def config_error(options: SetupOptions, repo_root: Path) -> str | None:
    if options.uninstall:
        return None
    return config_edits_error(repo_root / "topdown.toml", options.config_edits)


# [L3] Topdown.toml Action Row For The Tier-Tag Choice (None When Nothing Was Chosen On Install)
def tier_tags_row(options: SetupOptions, repo_root: Path) -> JsonMap | None:
    if options.uninstall or options.tier_tags is None:
        return None
    toml_path = repo_root / "topdown.toml"
    status = apply_tier_tags_file(
        toml_path, enabled=bool(options.tier_tags), dry_run=options.dry_run
    )
    return topdown_row("config", toml_path, status)


# [L3] Topdown.toml Action Row For The Loop-Name Choice (None When Nothing Was Chosen On Install)
def loop_names_row(options: SetupOptions, repo_root: Path) -> JsonMap | None:
    if options.uninstall or options.loop_names is None:
        return None
    toml_path = repo_root / "topdown.toml"
    status = apply_loop_names_file(
        toml_path, enabled=bool(options.loop_names), dry_run=options.dry_run
    )
    return topdown_row("config", toml_path, status)


# [L3] Error When The Existing topdown.toml Cannot Be Edited For The Loop-Name Choice
def loop_names_error(options: SetupOptions, repo_root: Path) -> str | None:
    if options.uninstall or options.loop_names is None:
        return None
    return threshold_toml_error(repo_root / "topdown.toml", "allow_loop_index_names")


# [L3] Error When The Repo's Existing topdown.toml Cannot Be Edited For The Tier-Tag Choice
def tier_tags_error(options: SetupOptions, repo_root: Path) -> str | None:
    if options.uninstall or options.tier_tags is None:
        return None
    return tier_tags_toml_error(repo_root / "topdown.toml")


# [L3] Effective Scope And Agents (Explicit Flags, Else Full-Uninstall Or Detected Defaults)
def _scope_and_agents(
    options: SetupOptions, repo_root: Path, *, full: bool
) -> tuple[str, tuple[str, ...]]:
    scope = options.scope or ("all" if full else "local")
    detected = detect_harnesses(repo_root, options.home_dir) or ("antigravity",)
    return scope, options.agents or (SUPPORTED_AGENTS if full else detected)
