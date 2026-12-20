"""`topdown init`: non-destructive onboarding with boundary proposals and a starter config."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import load_config_from_toml
from topdown.core.config_order import DEFAULT_ORDER, OrderDirection
from topdown.core.report.schema import SCHEMA_VERSION
from topdown.shell.harness_configs import SUPPORTED_AGENTS, JsonMap
from topdown.shell.init_finish import finish_init
from topdown.shell.init_propose import (
    propose_settings,
    summary_block,
    summary_config,
)
from topdown.shell.init_scan import (
    LANG_PACK_PATHS,
    RepoScan,
    detect_workspace_packages,
    normalize_dirs,
    proposed_levels,
    scan_repo_layout,
)
from topdown.shell.init_toml import (
    EXISTS_STATUS,
    StarterSettings,
    apply_starter_toml,
    build_init_manifest,
    build_starter_toml,
    edit_existing_threshold,
    format_init_text,
    refused_flag,
)
from topdown.shell.managed_docs import (
    build_agents_managed_block,
    build_agents_pointer_block,
    upsert_managed_agents_block,
)
from topdown.shell.onboard_menu import offer_menu_after_init
from topdown.shell.prompts import ask_confirm, is_interactive_tty
from topdown.shell.setup_cmd import (
    SetupOptions,
    execute_setup,
    resolve_home_dir,
)
from topdown.shell.setup_config import read_text_or_none
from topdown.shell.setup_prompts import prompt_interactive_setup
from topdown.shell.setup_support import (
    detect_harnesses,
    format_setup_text,
    has_session_start_hook,
)
from topdown.shell.tier_tag_notice import REMOVED_NOTICE, tier_tag_removed_notice

SETUP_CANCELLED = "Setup cancelled; no further changes made."
NO_FLAGS_MESSAGE = "Cannot combine --no-hooks and --no-skills: nothing to do."
UNREADABLE_STATUS = "exists but cannot be read (left untouched; see below)"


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
    install_digest: bool = True
    home_dir: Path | None = None
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    baseline: bool = False
    tier_tags: bool | None = None
    loop_names: bool | None = None


@dataclass(frozen=True)
class InitPlan:
    """Resolved inputs shared by the three init modes."""

    options: InitOptions
    scan: RepoScan
    agents_path: Path
    settings: StarterSettings


class ApplyOutcome(NamedTuple):
    """Statuses reported by one non-interactive apply run."""

    toml_status: str
    agents_status: str
    setup_manifest: JsonMap | None


# [entry] Entry Point: Returns The Process Exit Code
def run_init(options: InitOptions) -> int:
    error = validate_init_options(options) or _refused_flag_error(options)
    if error is not None:
        print(error, file=sys.stderr)
        return 2
    if options.tier_tags is not None:
        print(REMOVED_NOTICE, file=sys.stderr)
    root_dir = options.target_dir.resolve()
    scan = scan_repo_layout(root_dir)
    plan = InitPlan(
        options=options,
        scan=scan,
        agents_path=resolve_agents_doc_path(root_dir, options.agents_file),
        settings=settings_from_options(options, scan),
    )
    if options.yes or options.write_agents or options.agents or options.scope is not None:
        code = run_init_apply_mode(plan)
        return _finish_init(code, options, root_dir)
    if options.interactive or (is_interactive_tty() and not options.as_json):
        code, finished = run_init_interactive_mode(plan)
        code = _finish_init(code, options, root_dir)
        offer_menu_after_init(
            root_dir, finished=finished, code=code, skip=options.dry_run or options.as_json
        )
        return code
    toml_path = root_dir / "topdown.toml"
    toml_status = write_config_file(options, toml_path, build_starter_toml(plan.settings))
    manifest = build_init_manifest(scan, toml_status, plan.settings)
    if options.as_json:
        print(json.dumps({"schema_version": SCHEMA_VERSION, **manifest}, indent=2))
    else:
        notes = plan.scan.verify_notes
        print(
            init_summary_text(
                manifest,
                root_dir,
                plan.settings,
                toml_status,
                verify_notes=notes,
                flag_notice_printed=options.tier_tags is not None,
            )
        )
    return _finish_init(0, options, root_dir)


# Hand The Run's Options To The Post-Write Finish Step
def _finish_init(code: int, options: InitOptions, root_dir: Path) -> int:
    return finish_init(
        code,
        root_dir,
        dry_run=options.dry_run,
        as_json=options.as_json,
        baseline=options.baseline,
    )


# Non-Interactive Apply: topdown.toml, Optional Agents Block, Optional Harness Setup
def run_init_apply_mode(plan: InitPlan) -> int:
    options = plan.options
    has_setup_target = options.yes or bool(options.agents) or options.scope is not None
    installs_anything = options.install_hooks or options.install_skills
    if has_setup_target and not installs_anything:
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
    toml_status, agents_status = _write_apply_files(plan, block, write_agents=write_agents)
    setup_manifest, setup_err = _run_apply_setup(setup_opts, packs)
    if setup_err is not None:
        print(setup_err, file=sys.stderr)
        return 2
    outcome = ApplyOutcome(toml_status, agents_status, setup_manifest)
    print(_format_apply_output(plan, outcome))
    return 0


# Write topdown.toml And (Optionally) The Managed Agents Block; Returns Their Statuses
def _write_apply_files(plan: InitPlan, block: str, *, write_agents: bool) -> tuple[str, str]:
    options = plan.options
    toml_status = write_config_file(
        options, plan.scan.root_dir / "topdown.toml", build_starter_toml(plan.settings)
    )
    if not write_agents:
        return toml_status, "skipped"
    agents_status = upsert_managed_agents_block(plan.agents_path, block, dry_run=options.dry_run)
    return toml_status, agents_status


# Harness Setup Step Of Apply Mode (No Options Means The Step Is Skipped)
def _run_apply_setup(
    setup_opts: SetupOptions | None, packs: tuple[str, ...]
) -> tuple[JsonMap | None, str | None]:
    if setup_opts is None:
        return None, None
    return execute_setup(setup_opts, recommended_packs=packs)


# JSON Or Text Report Of One Apply-Mode Run
def _format_apply_output(plan: InitPlan, outcome: ApplyOutcome) -> str:
    options = plan.options
    manifest = build_init_manifest(plan.scan, outcome.toml_status, plan.settings)
    manifest.update(
        agents_md_status=outcome.agents_status,
        agents_md_file=options.agents_file or plan.agents_path.name,
        setup=outcome.setup_manifest,
    )
    if options.as_json:
        return json.dumps({"schema_version": SCHEMA_VERSION, **manifest}, indent=2)
    text = init_summary_text(
        manifest,
        plan.scan.root_dir,
        plan.settings,
        outcome.toml_status,
        verify_notes=plan.scan.verify_notes,
        flag_notice_printed=options.tier_tags is not None,
    )
    if outcome.setup_manifest is None:
        return text
    return f"{text}\n\n{format_setup_text(outcome.setup_manifest)}"


# TTY Walkthrough: Propose Boundaries, Write Config, Confirm Agents Block And Harness Setup
# Returns (exit code, finished); finished is False after a cancel
def run_init_interactive_mode(plan: InitPlan) -> tuple[int, bool]:
    options = plan.options
    if not (options.install_hooks or options.install_skills):
        print(NO_FLAGS_MESSAGE, file=sys.stderr)
        return 2, False
    settings = propose_settings(
        plan.scan,
        plan.settings,
        force=options.force,
        loop_names=options.loop_names,
    )
    if settings is None:
        print(SETUP_CANCELLED)
        return 0, False
    plan = replace(plan, settings=settings)
    block, packs = build_repo_managed_block(plan)
    toml_path = plan.scan.root_dir / "topdown.toml"
    toml_status = write_config_file(options, toml_path, build_starter_toml(settings))
    manifest = build_init_manifest(plan.scan, toml_status, settings)
    notes = plan.scan.verify_notes
    print(
        init_summary_text(
            manifest,
            plan.scan.root_dir,
            settings,
            toml_status,
            verify_notes=notes,
            flag_notice_printed=options.tier_tags is not None,
        )
    )
    confirm_agents = ask_confirm("Update AGENTS.md/CLAUDE.md with compact Topdown rules block?")
    if confirm_agents is None:
        print(SETUP_CANCELLED)
        return 0, False
    if confirm_agents:
        try:
            status = upsert_managed_agents_block(plan.agents_path, block, dry_run=options.dry_run)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2, False
        print(f"  {plan.agents_path.name}: {status}")
    return finish_interactive_setup(plan, packs)


# Ask For Harness Setup And Execute It; Returns (exit code, finished) like the walkthrough
def finish_interactive_setup(plan: InitPlan, packs: tuple[str, ...]) -> tuple[int, bool]:
    options = plan.options
    confirm_setup = ask_confirm("Configure agent harness hooks and skills now?")
    if not confirm_setup:
        if confirm_setup is None:
            print(SETUP_CANCELLED)
        return 0, confirm_setup is not None  # declining is finished; Ctrl-C/EOF (None) is not
    base = SetupOptions(
        target_dir=plan.scan.root_dir,
        home_dir=resolve_home_dir(options.home_dir),
        install_hooks=options.install_hooks,
        install_skills=options.install_skills,
        install_digest=options.install_digest,
        dry_run=options.dry_run,
    )
    chosen = prompt_interactive_setup(base, plan.scan.root_dir, ask_tiers=False)
    if chosen is None:
        return 0, False
    manifest, error = execute_setup(chosen, recommended_packs=packs)
    if error is not None or manifest is None:
        print(error or "Setup failed.", file=sys.stderr)
        return 2, False
    print(format_setup_text(manifest))
    print("Run 'topdown setup' anytime to add or switch local/global harnesses.")
    return 0, True


# Pre-Validate Agents Block And Harness Targets Before Any Write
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


# Validate Flag Values Before Scanning Or Prompting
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


# Why A Tier-Tag Or Loop-Name Flag Cannot Be Written (--force Replaces The File, So It Can)
def _refused_flag_error(options: InitOptions) -> str | None:
    if options.force:
        return None
    flags = {"allow_loop_index_names": options.loop_names}
    return refused_flag(options.target_dir.resolve() / "topdown.toml", flags)


# Starter Settings From CLI Flags And Scan Hints (Explicit Dir Flags Activate Boundaries)
def settings_from_options(options: InitOptions, scan: RepoScan) -> StarterSettings:
    return StarterSettings(
        exclude_dirs=scan.suggested_excludes,
        pure_dirs=normalize_dirs(options.pure_dirs),
        shell_dirs=normalize_dirs(options.shell_dirs),
        candidate_pure_dirs=scan.candidate_pure_dirs,
        candidate_shell_dirs=scan.candidate_shell_dirs,
        rule_levels=accepted_levels(options, scan),
        allow_loop_index_names=options.loop_names is True,
        workspace_packages=detect_workspace_packages(scan.root_dir),
        # A clean repo blocks on every finding from the start; any finding keeps the new-only mode.
        block_on="all" if sum(scan.findings.counts.values()) == 0 else "new",
        order=accepted_order(),
    )


# Proposed Rule Levels Are Written Only When --yes Accepts Them (Other Runs Just Print Them)
def accepted_levels(options: InitOptions, scan: RepoScan) -> tuple[tuple[str, str], ...]:
    if not options.yes:
        return ()
    return tuple(sorted(proposed_levels(scan).items()))


# Order Written Is Always The Default (callers-first); The Detected Style Is Printed Instead
def accepted_order() -> OrderDirection:
    return DEFAULT_ORDER


# AGENTS.md, Or CLAUDE.md When It Is The Only Agent Doc (Unless --agents-file Is Given)
def resolve_agents_doc_path(root_dir: Path, explicit_agents_file: str | None) -> Path:
    if explicit_agents_file:
        return root_dir / explicit_agents_file
    if (root_dir / "CLAUDE.md").is_file() and not (root_dir / "AGENTS.md").is_file():
        return root_dir / "CLAUDE.md"
    return root_dir / "AGENTS.md"


# Managed AGENTS.md Block Text And Recommended Packs
def build_repo_managed_block(plan: InitPlan) -> tuple[str, tuple[str, ...]]:
    scan, toml_path = plan.scan, plan.scan.root_dir / "topdown.toml"
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    packs = ("core/base.md", *lang_packs, *scan.recommended_zones)
    if has_session_start_hook(scan.root_dir, resolve_home_dir(plan.options.home_dir)):
        return build_agents_pointer_block(), packs
    pure, shell = plan.settings.pure_dirs, plan.settings.shell_dirs
    order: str = load_config_from_toml(build_starter_toml(plan.settings), "")[0].order
    kept_text = None if plan.options.force else read_text_or_none(toml_path)
    if kept_text is not None:
        config, _ = load_config_from_toml(kept_text, "")
        pure, shell, order = config.boundaries.pure_dirs, config.boundaries.shell_dirs, config.order
    block = build_agents_managed_block(
        languages=scan.languages,
        packs=packs,
        verify_commands=scan.suggested_verify_commands,
        pure_dirs=pure,
        shell_dirs=shell,
        order=order,
    )
    return block, packs


# Targets For The Setup Step Of `init --yes/--agent/--scope`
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
        install_digest=options.install_digest,
        dry_run=options.dry_run,
        yes=True,
        as_json=options.as_json,
    )


# Starter Config Write; An Existing File Is Kept, Except An Explicit Flag Edits Its Own Key
def write_config_file(options: InitOptions, toml_path: Path, content: str) -> str:
    status = apply_starter_toml(toml_path, content, dry_run=options.dry_run, force=options.force)
    if status != EXISTS_STATUS:
        return status
    edit = edit_existing_threshold(
        toml_path, "allow_loop_index_names", options.loop_names, dry_run=options.dry_run
    )
    return f"exists (kept; {edit})" if edit else status


# Init Summary: The Text Summary, Then The Coverage Block Shared With setup
def init_summary_text(
    manifest: dict[str, object],
    root_dir: Path,
    settings: StarterSettings,
    toml_status: str,
    *,
    verify_notes: tuple[str, ...] = (),
    flag_notice_printed: bool = False,
) -> str:
    block = summary_block(root_dir, toml_status, settings, verify_notes, proposals=manifest)
    shown = manifest
    if toml_status.startswith("exists") and summary_config(root_dir, settings, toml_status)[1]:
        shown = {**manifest, "topdown_toml_status": UNREADABLE_STATUS}
    notice = "" if flag_notice_printed else tier_tag_removed_notice(root_dir)
    lines = [format_init_text(shown), *block, *([notice] if notice else [])]
    return "\n".join(lines)
