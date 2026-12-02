"""Interactive TTY prompts for `topdown setup` and `topdown uninstall`."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from topdown.shell.assets import SKILL_NAMES
from topdown.shell.harness_configs import SUPPORTED_AGENTS, topdown_path_warning
from topdown.shell.init_toml import TIER_TAG_QUESTION
from topdown.shell.prompts import ask_checkbox, ask_confirm, ask_select
from topdown.shell.runner import load_effective_config
from topdown.shell.setup_support import SetupOptions, detect_harnesses
from topdown.shell.tier_tag_notice import sets_tier_key

AGENT_CHOICES: tuple[tuple[str, str], ...] = (
    ("antigravity", "Antigravity"),
    ("claude", "Claude Code"),
    ("cursor", "Cursor"),
    ("generic", "Generic AGENTS.md (skills only)"),
    ("opencode", "OpenCode"),
)
SETUP_CANCELLED = "Setup cancelled; no changes made."
GLOBAL_HOOKS_NOTE = (
    "Global hooks stay silent in repositories without topdown.toml; "
    "you can re-run topdown setup anytime to add global or local targets."
)
SKILLS_PROMPT = f"Install Topdown skills ({', '.join(SKILL_NAMES)}; topdown-audit is human-only)?"


# [L2] Interactive Prompts For Harness, Scope, Hooks, Skills, And The Tier-Tag Requirement
def prompt_interactive_setup(
    options: SetupOptions, repo_root: Path, *, ask_tiers: bool = True
) -> SetupOptions | None:
    detected = detect_harnesses(repo_root, options.home_dir) or ("antigravity",)
    agents = ask_checkbox("Select harnesses to configure:", AGENT_CHOICES, defaults=detected)
    if not agents:
        print(SETUP_CANCELLED)
        return None
    warning = topdown_path_warning()
    if warning is not None:
        print(warning)
    print(GLOBAL_HOOKS_NOTE)
    scope_choices = (
        ("local", f"Project local ({repo_root})"),
        ("global", f"User global ({options.home_dir})"),
    )
    scope = ask_select("Select installation scope:", scope_choices, default="local")
    hooks = ask_confirm("Install Topdown PostToolUse hooks?") if options.install_hooks else False
    skills = ask_confirm(SKILLS_PROMPT) if options.install_skills else False
    if _is_cancelled(scope, hooks, skills):
        print(SETUP_CANCELLED)
        return None
    tier_tags = options.tier_tags
    if ask_tiers and tier_tags is None:
        default = _current_tier_tags(repo_root)
        tier_tags = ask_confirm(TIER_TAG_QUESTION, default=default)
        if tier_tags is None:
            print(SETUP_CANCELLED)
            return None
        if tier_tags == default and _keyless_config_exists(repo_root):
            tier_tags = None  # Why: an unchanged answer leaves an existing config byte for byte
    return replace(
        options,
        target_dir=repo_root,
        scope=scope,
        agents=agents,
        install_hooks=hooks,
        install_skills=skills,
        tier_tags=tier_tags,
    )


# [L3] Whether The Repo Root Holds A topdown.toml That Never Sets require_tier_tags
def _keyless_config_exists(repo_root: Path) -> bool:
    toml_path = repo_root / "topdown.toml"
    return toml_path.is_file() and not sets_tier_key(toml_path)


# [L3] The Tier-Tag Requirement The Repo's Config Already Gives (Default Off When There Is None)
def _current_tier_tags(repo_root: Path) -> bool:
    config, error = load_effective_config(repo_root, None)
    if error is not None:
        return False
    return config.thresholds.require_tier_tags


# [L3] True When Any Answer Was Cancelled Or Neither Hooks Nor Skills Were Chosen
def _is_cancelled(scope: str | None, hooks: bool | None, skills: bool | None) -> bool:
    if scope is None or hooks is None or skills is None:
        return True
    return not (hooks or skills)


# [L3] Interactive Prompts For Uninstall Scope, Harnesses, And Confirmation
def prompt_interactive_uninstall(options: SetupOptions, repo_root: Path) -> SetupOptions | None:
    scope_choices = (
        ("all", "All (local + global)"),
        ("local", f"Project local ({repo_root})"),
        ("global", f"User global ({options.home_dir})"),
    )
    scope = ask_select("Select uninstall scope:", scope_choices, default="all")
    agents = None
    if scope is not None:
        agents = ask_checkbox(
            "Select harnesses to uninstall:", AGENT_CHOICES, defaults=SUPPORTED_AGENTS
        )
    confirmed = bool(agents) and ask_confirm(
        f"Remove Topdown hooks/skills for {', '.join(agents or ())} ({scope})?", default=False
    )
    if not confirmed or agents is None or scope is None:
        print("Uninstall cancelled; no changes made.")
        return None
    return replace(options, target_dir=repo_root, scope=scope, agents=agents)
