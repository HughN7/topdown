"""`topdown init`: non-destructive onboarding with boundary proposals and a starter config."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import load_config_from_toml
from topdown.core.config_order import DEFAULT_ORDER, OrderDirection
from topdown.shell.check_options import CheckOptions
from topdown.shell.check_run import run_check
from topdown.shell.git import git_root_of
from topdown.shell.harness_configs import SUPPORTED_AGENTS, JsonMap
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
    WRITTEN_STATUSES,
    StarterSettings,
    apply_starter_toml,
    build_init_manifest,
    build_starter_toml,
    edit_existing_threshold,
    format_init_text,
)
from topdown.shell.managed_docs import build_agents_managed_block, upsert_managed_agents_block
from topdown.shell.onboard_report import emit_onboard
from topdown.shell.prompts import ask_confirm, is_interactive_tty
from topdown.shell.setup_cmd import (
    SetupOptions,
    execute_setup,
    offer_settings_menu,
    resolve_home_dir,
)
from topdown.shell.setup_config import read_text_or_none
from topdown.shell.setup_prompts import prompt_interactive_setup
from topdown.shell.setup_support import detect_harnesses, format_setup_text
from topdown.shell.trust import write_trust
from topdown.shell.trust_ref import trust_point_known

SETUP_CANCELLED = "Setup cancelled; no further changes made."
NO_FLAGS_MESSAGE = "Cannot combine --no-hooks and --no-skills: nothing to do."
CI_BASELINE_NAME = ".topdown-baseline.json"
CI_RATCHET_COMMAND = f"CI: topdown check --baseline {CI_BASELINE_NAME} ."
CI_RATCHET_NOTE = (
    "Violations an agent commits become legacy for the hook; the CI ratchet is what catches them."
)
TRUST_UNCHANGED_MESSAGE = (
    "Trust point unchanged (topdown.toml was kept); "
    "a human runs `topdown trust` to approve the current state."
)
UNREADABLE_STATUS = "exists but cannot be read (left untouched; see below)"
TRUST_KEPT_MESSAGE = "Topdown trust point kept; a human runs `topdown trust` to approve new code."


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
        code, toml_written = run_init_apply_mode(plan)
        return _finish_init(code, options, root_dir, toml_written)
    if options.interactive or (is_interactive_tty() and not options.as_json):
        code, toml_written, finished = run_init_interactive_mode(plan)
        code = _finish_init(code, options, root_dir, toml_written)
        if finished and code == 0 and not (options.dry_run or options.as_json):
            offer_settings_menu(root_dir)  # after the trust point: the offer writes no approval
        return code
    toml_path = root_dir / "topdown.toml"
    toml_status = write_config_file(options, toml_path, build_starter_toml(plan.settings))
    manifest = build_init_manifest(scan, toml_status, plan.settings)
    if options.as_json:
        print(json.dumps(manifest, indent=2))
    else:
        notes = plan.scan.verify_notes
        print(init_summary_text(manifest, root_dir, plan.settings, toml_status, verify_notes=notes))
    return _finish_init(0, options, root_dir, toml_status in WRITTEN_STATUSES)


# [L1] Trust Point And Ratchet Baseline After A Successful Init (Skipped On Failure And --dry-run)
def _finish_init(code: int, options: InitOptions, root_dir: Path, toml_written: bool) -> int:
    if code == 0 and not options.dry_run:
        _record_trust_point(root_dir, toml_written, options.force)
    if code == 0:  # Why: after the trust point, so the approval line says what the hooks will see
        emit_onboard(root_dir, as_json=options.as_json)
    if code != 0 or options.dry_run or not options.baseline:
        return code
    return write_ci_baseline(root_dir)


# [L2] Record The Trust Point Only On A First Setup (Or --force) That Wrote topdown.toml
def _record_trust_point(root_dir: Path, toml_written: bool, force: bool) -> None:
    if not toml_written:
        print(TRUST_UNCHANGED_MESSAGE, file=sys.stderr)
        return
    git_top = git_root_of(root_dir)
    if not force and git_top is not None and trust_point_known(git_top):
        print(TRUST_KEPT_MESSAGE, file=sys.stderr)
        return
    record, reason = write_trust(root_dir)
    if record is None:
        print(f"Topdown trust point not recorded: {reason}.", file=sys.stderr)
        return
    if reason is not None:
        print(f"Topdown trust point recorded; backup ref not written: {reason}.", file=sys.stderr)
    print(
        "Topdown trust point recorded (.topdown/trust.toml); commit it with topdown.toml.",
        file=sys.stderr,
    )


# [L2] Write The CI Ratchet Baseline Through The Check Pipeline, Then Print How CI Uses It
def write_ci_baseline(root_dir: Path) -> int:
    code = run_check(
        CheckOptions(paths=(str(root_dir),), write_baseline=root_dir / CI_BASELINE_NAME)
    )
    if code != 0:
        return code
    print(CI_RATCHET_COMMAND, file=sys.stderr)
    print(CI_RATCHET_NOTE, file=sys.stderr)
    return 0


# [L1] Non-Interactive Apply: topdown.toml, Optional Agents Block, Optional Harness Setup
def run_init_apply_mode(plan: InitPlan) -> tuple[int, bool]:
    options = plan.options
    has_setup_target = options.yes or bool(options.agents) or options.scope is not None
    installs_anything = options.install_hooks or options.install_skills
    if has_setup_target and not installs_anything:
        print(NO_FLAGS_MESSAGE, file=sys.stderr)
        return 2, False
    block, packs = build_repo_managed_block(plan)
    write_agents = options.write_agents or options.yes
    setup_opts = setup_options_for(plan) if has_setup_target else None
    precheck_err = precheck_apply(
        plan, block, packs, setup_opts=setup_opts, write_agents=write_agents
    )
    if precheck_err is not None:
        print(precheck_err, file=sys.stderr)
        return 2, False
    toml_status, agents_status = _write_apply_files(plan, block, write_agents=write_agents)
    toml_written = toml_status in WRITTEN_STATUSES
    setup_manifest, setup_err = _run_apply_setup(setup_opts, packs)
    if setup_err is not None:
        print(setup_err, file=sys.stderr)
        return 2, toml_written
    outcome = ApplyOutcome(toml_status, agents_status, setup_manifest)
    print(_format_apply_output(plan, outcome))
    return 0, toml_written


# [L2] Write topdown.toml And (Optionally) The Managed Agents Block; Returns Their Statuses
def _write_apply_files(plan: InitPlan, block: str, *, write_agents: bool) -> tuple[str, str]:
    options = plan.options
    toml_status = write_config_file(
        options, plan.scan.root_dir / "topdown.toml", build_starter_toml(plan.settings)
    )
    if not write_agents:
        return toml_status, "skipped"
    agents_status = upsert_managed_agents_block(plan.agents_path, block, dry_run=options.dry_run)
    return toml_status, agents_status


# [L2] Harness Setup Step Of Apply Mode (No Options Means The Step Is Skipped)
def _run_apply_setup(
    setup_opts: SetupOptions | None, packs: tuple[str, ...]
) -> tuple[JsonMap | None, str | None]:
    if setup_opts is None:
        return None, None
    return execute_setup(setup_opts, recommended_packs=packs)


# [L2] JSON Or Text Report Of One Apply-Mode Run
def _format_apply_output(plan: InitPlan, outcome: ApplyOutcome) -> str:
    options = plan.options
    manifest = build_init_manifest(plan.scan, outcome.toml_status, plan.settings)
    manifest.update(
        agents_md_status=outcome.agents_status,
        agents_md_file=options.agents_file or plan.agents_path.name,
        setup=outcome.setup_manifest,
    )
    if options.as_json:
        return json.dumps(manifest, indent=2)
    text = init_summary_text(
        manifest,
        plan.scan.root_dir,
        plan.settings,
        outcome.toml_status,
        verify_notes=plan.scan.verify_notes,
    )
    if outcome.setup_manifest is None:
        return text
    return f"{text}\n\n{format_setup_text(outcome.setup_manifest)}"


# [L1] TTY Walkthrough: Propose Boundaries, Write Config, Confirm Agents Block And Harness Setup
# Returns (exit code, toml written, finished); finished is False after a cancel
def run_init_interactive_mode(plan: InitPlan) -> tuple[int, bool, bool]:
    options = plan.options
    if not (options.install_hooks or options.install_skills):
        print(NO_FLAGS_MESSAGE, file=sys.stderr)
        return 2, False, False
    settings = propose_settings(
        plan.scan,
        plan.settings,
        force=options.force,
        tier_tags=options.tier_tags,
        loop_names=options.loop_names,
    )
    if settings is None:
        print(SETUP_CANCELLED)
        return 0, False, False
    plan = replace(plan, settings=settings)
    block, packs = build_repo_managed_block(plan)
    toml_path = plan.scan.root_dir / "topdown.toml"
    toml_status = write_config_file(options, toml_path, build_starter_toml(settings))
    toml_written = toml_status in WRITTEN_STATUSES
    manifest = build_init_manifest(plan.scan, toml_status, settings)
    notes = plan.scan.verify_notes
    print(
        init_summary_text(manifest, plan.scan.root_dir, settings, toml_status, verify_notes=notes)
    )
    confirm_agents = ask_confirm("Update AGENTS.md/CLAUDE.md with compact Topdown rules block?")
    if confirm_agents is None:
        print(SETUP_CANCELLED)
        return 0, toml_written, False
    if confirm_agents:
        try:
            status = upsert_managed_agents_block(plan.agents_path, block, dry_run=options.dry_run)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2, toml_written, False
        print(f"  {plan.agents_path.name}: {status}")
    code, finished = finish_interactive_setup(plan, packs)
    return code, toml_written, finished


# [L2] Ask For Harness Setup And Execute It; Returns (exit code, finished) like the walkthrough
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


# [L1] Starter Settings From CLI Flags And Scan Hints (Explicit Dir Flags Activate Boundaries)
def settings_from_options(options: InitOptions, scan: RepoScan) -> StarterSettings:
    return StarterSettings(
        exclude_dirs=scan.suggested_excludes,
        pure_dirs=normalize_dirs(options.pure_dirs),
        shell_dirs=normalize_dirs(options.shell_dirs),
        candidate_pure_dirs=scan.candidate_pure_dirs,
        candidate_shell_dirs=scan.candidate_shell_dirs,
        rule_levels=accepted_levels(options, scan),
        # Tags are optional by default; the key is still written, so a later default change shows.
        require_tier_tags=options.tier_tags is True,
        allow_loop_index_names=options.loop_names is True,
        workspace_packages=detect_workspace_packages(scan.root_dir),
        # A clean repo blocks on every finding from the start; any finding keeps the new-only mode.
        block_on="all" if sum(scan.findings.counts.values()) == 0 else "new",
        order=accepted_order(),
    )


# [L2] Proposed Rule Levels Are Written Only When --yes Accepts Them (Other Runs Just Print Them)
def accepted_levels(options: InitOptions, scan: RepoScan) -> tuple[tuple[str, str], ...]:
    if not options.yes:
        return ()
    return tuple(sorted(proposed_levels(scan).items()))


# [L2] Order Written Is Always The Default (callers-first); The Detected Style Is Printed Instead
def accepted_order() -> OrderDirection:
    return DEFAULT_ORDER


# [L3] AGENTS.md, Or CLAUDE.md When It Is The Only Agent Doc (Unless --agents-file Is Given)
def resolve_agents_doc_path(root_dir: Path, explicit_agents_file: str | None) -> Path:
    if explicit_agents_file:
        return root_dir / explicit_agents_file
    if (root_dir / "CLAUDE.md").is_file() and not (root_dir / "AGENTS.md").is_file():
        return root_dir / "CLAUDE.md"
    return root_dir / "AGENTS.md"


# [L2] Managed AGENTS.md Block Text And Recommended Packs
def build_repo_managed_block(plan: InitPlan) -> tuple[str, tuple[str, ...]]:
    scan, toml_path = plan.scan, plan.scan.root_dir / "topdown.toml"
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    packs = ("core/base.md", *lang_packs, *scan.recommended_zones)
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
        install_digest=options.install_digest,
        dry_run=options.dry_run,
        yes=True,
        as_json=options.as_json,
    )


# [L3] Starter Config Write; An Existing File Is Kept, Except An Explicit Flag Edits Its Own Key
def write_config_file(options: InitOptions, toml_path: Path, content: str) -> str:
    status = apply_starter_toml(toml_path, content, dry_run=options.dry_run, force=options.force)
    if status != EXISTS_STATUS:
        return status
    edits = [
        text
        for text in (
            edit_existing_threshold(
                toml_path, "require_tier_tags", options.tier_tags, dry_run=options.dry_run
            ),
            edit_existing_threshold(
                toml_path, "allow_loop_index_names", options.loop_names, dry_run=options.dry_run
            ),
        )
        if text
    ]
    return f"exists (kept; {'; '.join(edits)})" if edits else status


# [L3] Init Summary: The Text Summary, Then The Coverage Block Shared With setup
def init_summary_text(
    manifest: dict[str, object],
    root_dir: Path,
    settings: StarterSettings,
    toml_status: str,
    *,
    verify_notes: tuple[str, ...] = (),
) -> str:
    block = summary_block(root_dir, toml_status, settings, verify_notes, proposals=manifest)
    shown = manifest
    if toml_status.startswith("exists") and summary_config(root_dir, settings, toml_status)[1]:
        shown = {**manifest, "topdown_toml_status": UNREADABLE_STATUS}
    lines = [format_init_text(shown), *block]
    return "\n".join(lines)
