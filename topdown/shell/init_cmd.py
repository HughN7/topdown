"""`topdown init`: non-destructive onboarding with boundary proposals and a starter config."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from topdown.core.config import KNOWN_RULE_KEYS, load_config_from_toml
from topdown.shell.harness_configs import SUPPORTED_AGENTS
from topdown.shell.init_scan import LANG_PACK_PATHS, RepoScan, normalize_dirs, scan_repo_layout
from topdown.shell.init_toml import (
    StarterSettings,
    apply_starter_toml,
    build_init_manifest,
    build_starter_toml,
    format_init_text,
)
from topdown.shell.managed_docs import build_agents_managed_block, upsert_managed_agents_block
from topdown.shell.prompts import ask_checkbox, ask_confirm, is_interactive_tty
from topdown.shell.setup_cmd import SetupOptions, execute_setup, resolve_home_dir
from topdown.shell.setup_prompts import prompt_interactive_setup
from topdown.shell.setup_support import detect_harnesses, format_setup_text

RULE_FAMILIES = tuple(sorted(key for key in KNOWN_RULE_KEYS if "/" not in key))
NO_FLAGS_MESSAGE = "Cannot combine --no-hooks and --no-skills: nothing to do."


@dataclass(frozen=True)
class InitOptions:
    target_dir: Path
    dry_run: bool = False
    force: bool = False
    as_json: bool = False
    interactive: bool = False
    yes: bool = False
    write_agents: bool = False
    agents_file: str | None = None
    scope: str | None = None
    agents: tuple[str, ...] = ()
    install_hooks: bool = True
    install_skills: bool = True
    home_dir: Path | None = None
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()


@dataclass(frozen=True)
class InitPlan:
    """Resolved inputs shared by the three init modes."""

    options: InitOptions
    scan: RepoScan
    agents_path: Path
    settings: StarterSettings


# [L0] Entry Point: Returns The Process Exit Code
def run_init(options: InitOptions) -> int:
    error = validate_init_options(options)
    if error is not None:
        print(error, file=sys.stderr)
        return 2
    root_dir = options.target_dir.resolve()
    scan = scan_repo_layout(root_dir)
    plan = InitPlan(
        options=options,
        scan=scan,
        agents_path=resolve_agents_doc_path(root_dir, options.agents_file),
        settings=settings_from_options(options, scan),
    )
    if options.yes or options.write_agents or options.agents or options.scope is not None:
        return run_init_apply_mode(plan)
    if options.interactive or (is_interactive_tty() and not options.as_json):
        return run_init_interactive_mode(plan)
    toml_path = root_dir / "topdown.toml"
    toml_status = apply_starter_toml(
        toml_path, build_starter_toml(plan.settings), dry_run=options.dry_run, force=options.force
    )
    manifest = build_init_manifest(scan, toml_status, plan.settings)
    print(json.dumps(manifest, indent=2) if options.as_json else format_init_text(manifest))
    return 0


# [L1] Non-Interactive Apply: topdown.toml, Optional Agents Block, Optional Harness Setup
def run_init_apply_mode(plan: InitPlan) -> int:
    options = plan.options
    has_setup_target = options.yes or bool(options.agents) or options.scope is not None
    if has_setup_target and not (options.install_hooks or options.install_skills):
        print(NO_FLAGS_MESSAGE, file=sys.stderr)
        return 2
    block, packs = build_repo_managed_block(plan)
    write_agents = options.write_agents or options.yes
    setup_opts = setup_options_for(plan) if has_setup_target else None
    precheck_err = precheck_apply(
        plan, block, packs, setup_opts=setup_opts, write_agents=write_agents
    )
    if precheck_err is not None:
        print(precheck_err, file=sys.stderr)
        return 2
    toml_path = plan.scan.root_dir / "topdown.toml"
    content = build_starter_toml(plan.settings)
    toml_status = apply_starter_toml(
        toml_path, content, dry_run=options.dry_run, force=options.force
    )
    agents_status = "skipped"
    if write_agents:
        agents_status = upsert_managed_agents_block(
            plan.agents_path, block, dry_run=options.dry_run
        )
    setup_manifest, setup_err = (None, None)
    if setup_opts is not None:
        setup_manifest, setup_err = execute_setup(setup_opts, recommended_packs=packs)
    if setup_err is not None:
        print(setup_err, file=sys.stderr)
        return 2
    manifest = build_init_manifest(plan.scan, toml_status, plan.settings)
    manifest.update(
        agents_md_status=agents_status,
        agents_md_file=options.agents_file or plan.agents_path.name,
        setup=setup_manifest,
    )
    text = format_init_text(manifest)
    if setup_manifest is not None:
        text = f"{text}\n\n{format_setup_text(setup_manifest)}"
    print(json.dumps(manifest, indent=2) if options.as_json else text)
    return 0


# [L1] TTY Walkthrough: Propose Boundaries, Write Config, Confirm Agents Block And Harness Setup
def run_init_interactive_mode(plan: InitPlan) -> int:
    options = plan.options
    if not (options.install_hooks or options.install_skills):
        print(NO_FLAGS_MESSAGE, file=sys.stderr)
        return 2
    settings = propose_settings(plan)
    if settings is None:
        print("Setup cancelled; no further changes made.")
        return 0
    plan = replace(plan, settings=settings)
    block, packs = build_repo_managed_block(plan)
    toml_path = plan.scan.root_dir / "topdown.toml"
    toml_status = apply_starter_toml(
        toml_path, build_starter_toml(settings), dry_run=options.dry_run, force=options.force
    )
    print(format_init_text(build_init_manifest(plan.scan, toml_status, settings)))
    confirm_agents = ask_confirm("Update AGENTS.md/CLAUDE.md with compact Topdown rules block?")
    if confirm_agents is None:
        print("Setup cancelled; no further changes made.")
        return 0
    if confirm_agents:
        try:
            status = upsert_managed_agents_block(plan.agents_path, block, dry_run=options.dry_run)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(f"  {plan.agents_path.name}: {status}")
    return finish_interactive_setup(plan, packs)


# [L2] Ask For Harness Setup And Execute It
def finish_interactive_setup(plan: InitPlan, packs: tuple[str, ...]) -> int:
    options = plan.options
    confirm_setup = ask_confirm("Configure agent harness hooks and skills now?")
    if not confirm_setup:
        if confirm_setup is None:
            print("Setup cancelled; no further changes made.")
        return 0
    base = SetupOptions(
        target_dir=plan.scan.root_dir,
        home_dir=resolve_home_dir(options.home_dir),
        install_hooks=options.install_hooks,
        install_skills=options.install_skills,
        dry_run=options.dry_run,
    )
    chosen = prompt_interactive_setup(base, plan.scan.root_dir)
    if chosen is None:
        return 0
    manifest, error = execute_setup(chosen, recommended_packs=packs)
    if error is not None or manifest is None:
        print(error or "Setup failed.", file=sys.stderr)
        return 2
    print(format_setup_text(manifest))
    print("Run 'topdown setup' anytime to add or switch local/global harnesses.")
    return 0


# [L2] Interactive Boundary/Threshold/Rule Proposals (Detected Dirs Are Defaults, Never Silent)
def propose_settings(plan: InitPlan) -> StarterSettings | None:
    options, scan, settings = plan.options, plan.scan, plan.settings
    if (scan.root_dir / "topdown.toml").exists() and not options.force:
        return settings
    choices = tuple((name, name) for name in scan.source_dirs)
    pure = settings.pure_dirs
    if not pure and choices:
        pure = ask_checkbox(
            "Select pure_dirs (no I/O imports allowed):", choices, defaults=scan.candidate_pure_dirs
        )
    shell_choices = tuple(choice for choice in choices if choice[0] not in (pure or ()))
    shell = settings.shell_dirs
    if pure is not None and not shell and shell_choices:
        shell = ask_checkbox(
            "Select shell_dirs (I/O adapters, CLIs, entry points):",
            shell_choices,
            defaults=tuple(
                shell_dir for shell_dir in scan.candidate_shell_dirs if shell_dir not in pure
            ),
        )
    if pure is None or shell is None:
        return None
    exhaustive = (
        ask_confirm("Require every source dir to be mapped (exhaustive_dirs)?")
        if (pure or shell)
        else True
    )
    tiers = ask_confirm("Require [L0]-[L3] tier tags on every function?")
    disabled = ask_checkbox("Opt out of any rule families? (default: none)", rule_choices())
    if exhaustive is None or tiers is None or disabled is None:
        return None
    return replace(
        settings,
        pure_dirs=pure,
        shell_dirs=shell,
        exhaustive_dirs=exhaustive,
        require_tier_tags=tiers,
        disabled_rules=disabled,
    )


# [L3] Pre-Validate Agents Block And Harness Targets Before Any Write
def precheck_apply(
    plan: InitPlan,
    block: str,
    packs: tuple[str, ...],
    *,
    setup_opts: SetupOptions | None,
    write_agents: bool,
) -> str | None:
    try:
        if write_agents:
            upsert_managed_agents_block(plan.agents_path, block, dry_run=True)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return str(exc)
    if setup_opts is None or plan.options.dry_run:
        return None
    return execute_setup(replace(setup_opts, dry_run=True), recommended_packs=packs)[1]


# [L3] Validate Flag Values Before Scanning Or Prompting
def validate_init_options(options: InitOptions) -> str | None:
    if not options.target_dir.is_dir():
        return f"Directory not found: {options.target_dir}"
    if options.scope is not None and options.scope not in {"local", "global"}:
        return f"Invalid --scope value: {options.scope}"
    unknown = [agent for agent in options.agents if agent not in SUPPORTED_AGENTS]
    if unknown:
        return f"Unsupported agent value: {', '.join(unknown)}"
    if options.agents_file is not None and not options.agents_file.strip():
        return "Invalid --agents-file value: path cannot be empty."
    if options.interactive and options.as_json:
        return "Cannot combine --interactive and --json."
    both = set(normalize_dirs(options.pure_dirs)) & set(normalize_dirs(options.shell_dirs))
    return f"Directories cannot be both pure and shell: {', '.join(sorted(both))}" if both else None


# [L3] Starter Settings From CLI Flags And Scan Hints (Explicit Dir Flags Activate Boundaries)
def settings_from_options(options: InitOptions, scan: RepoScan) -> StarterSettings:
    return StarterSettings(
        exclude_dirs=scan.suggested_excludes,
        pure_dirs=normalize_dirs(options.pure_dirs),
        shell_dirs=normalize_dirs(options.shell_dirs),
        candidate_pure_dirs=scan.candidate_pure_dirs,
        candidate_shell_dirs=scan.candidate_shell_dirs,
    )


# [L3] AGENTS.md, Or CLAUDE.md When It Is The Only Agent Doc (Unless --agents-file Is Given)
def resolve_agents_doc_path(root_dir: Path, explicit_agents_file: str | None) -> Path:
    if explicit_agents_file:
        return root_dir / explicit_agents_file
    if (root_dir / "CLAUDE.md").is_file() and not (root_dir / "AGENTS.md").is_file():
        return root_dir / "CLAUDE.md"
    return root_dir / "AGENTS.md"


# [L3] Managed AGENTS.md Block Text And Recommended Packs
def build_repo_managed_block(plan: InitPlan) -> tuple[str, tuple[str, ...]]:
    scan, toml_path = plan.scan, plan.scan.root_dir / "topdown.toml"
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    packs = ("core/base.md", *lang_packs, *scan.recommended_zones)
    pure, shell = plan.settings.pure_dirs, plan.settings.shell_dirs
    if not plan.options.force and toml_path.is_file():
        config, _ = load_config_from_toml(toml_path.read_text(encoding="utf-8"), "")
        pure, shell = config.boundaries.pure_dirs, config.boundaries.shell_dirs
    block = build_agents_managed_block(
        languages=scan.languages,
        packs=packs,
        verify_commands=scan.suggested_verify_commands,
        pure_dirs=pure,
        shell_dirs=shell,
    )
    return block, packs


# [L3] Targets For The Setup Step Of `init --yes/--agent/--scope`
def setup_options_for(plan: InitPlan) -> SetupOptions:
    options = plan.options
    home_dir = resolve_home_dir(options.home_dir)
    detected = detect_harnesses(plan.scan.root_dir, home_dir) or ("antigravity",)
    return SetupOptions(
        target_dir=plan.scan.root_dir,
        home_dir=home_dir,
        scope=options.scope or "local",
        agents=options.agents or detected,
        install_hooks=options.install_hooks,
        install_skills=options.install_skills,
        dry_run=options.dry_run,
        yes=True,
        as_json=options.as_json,
    )


# [L3] Checkbox Choices For Opting Out Of Rule Families
def rule_choices() -> tuple[tuple[str, str], ...]:
    return tuple((rule, rule) for rule in RULE_FAMILIES)
