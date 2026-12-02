"""Interactive boundary, threshold, and proposed-rule-level confirmations for `topdown init`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from topdown.core.boundary_coverage import boundary_coverage
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_order import OrderDirection
from topdown.shell.discovery import is_supported_target
from topdown.shell.init_scan import (
    RepoScan,
    fixed_skip_names,
    proposed_levels,
    proposed_order,
    scan_repo_layout,
)
from topdown.shell.init_toml import (
    TIER_TAG_QUESTION,
    StarterSettings,
    build_init_manifest,
    build_starter_toml,
)
from topdown.shell.prompts import ask_checkbox, ask_confirm, ask_select
from topdown.shell.workspace_config import read_config_file

ORDER_CHOICES = (
    ("callers-first", "callers-first: callers above the helpers they call"),
    ("callees-first", "callees-first: helpers above their callers"),
)
# Agent tool folders not already skipped by default; offered for exclusion in interactive init.
# .claude, .codex and .cursor are skipped by default already (discovery.SKIP_DIRS), so not offered.
AGENT_FOLDER_CANDIDATES = (".agents", ".gemini", ".opencode", ".windsurf", ".superpowers")
CANDIDATE_LABELS = (("candidate_pure_dirs", "pure_dirs"), ("candidate_shell_dirs", "shell_dirs"))
NO_BOUNDARIES_NOTE = (
    "No pure_dirs or shell_dirs chosen, so boundaries stay off (no CANON-02 boundary checks). "
    "Set them in topdown.toml later to turn boundaries on."
)


class ToggleAnswers(NamedTuple):
    """Answers to the yes/no questions asked after the directory choices; None means cancelled."""

    exhaustive: bool | None
    tiers: bool | None
    levels: tuple[tuple[str, str], ...] | None


# [L0] Interactive Boundary/Tier/Level Proposals (Detected Dirs Are Defaults, Never Silent)
def propose_settings(
    scan: RepoScan, settings: StarterSettings, *, force: bool, tier_tags: bool | None = None
) -> StarterSettings | None:
    if (scan.root_dir / "topdown.toml").exists() and not force:
        return settings
    pure = _ask_pure_dirs(scan, settings)
    shell = _ask_shell_dirs(scan, settings, pure)
    if pure is None or shell is None:
        return None
    if not (pure or shell):
        print(NO_BOUNDARIES_NOTE)
    excluded = _ask_agent_folders(scan)
    if excluded is None:
        return None
    answers = _ask_toggles(
        has_dirs=bool(pure or shell), proposals=proposed_levels(scan), tier_tags=tier_tags
    )
    if None in answers:
        return None
    order = ask_order(scan)
    if order is None:
        return None
    return replace(
        settings,
        pure_dirs=pure,
        shell_dirs=shell,
        exclude_dirs=tuple(dict.fromkeys((*settings.exclude_dirs, *excluded))),
        exhaustive_dirs=bool(answers.exhaustive),
        require_tier_tags=bool(answers.tiers),
        rule_levels=answers.levels or (),
        order=order,
    )


# [L2] Order Direction Picked By The User (The Detected Direction Is The Default)
def ask_order(scan: RepoScan) -> OrderDirection | None:
    proposed = proposed_order(scan)
    picked = ask_select(
        f"Order direction for CANON-01/order (existing code suggests {proposed}):",
        ORDER_CHOICES,
        default=proposed,
    )
    if picked is None:
        return None
    return "callees-first" if picked == "callees-first" else "callers-first"


# [L2] Agent Folders To Exclude From Checks (Interactive Only; Default None; Shows What Each Stops)
def _ask_agent_folders(scan: RepoScan) -> tuple[str, ...] | None:
    choices: list[tuple[str, str]] = []
    for name in AGENT_FOLDER_CANDIDATES:
        folder = scan.root_dir / name
        if not folder.is_dir():
            continue
        count = sum(1 for path in folder.rglob("*") if path.is_file() and is_supported_target(path))
        label = f"{name}/ stops checking this folder ({count} source file(s) now checked)"
        choices.append((name, label))
    if not choices:
        return ()
    return ask_checkbox(
        "Exclude agent folders from checks? (none selected = keep checking them)",
        tuple(choices),
        defaults=(),
    )


# [L2] pure_dirs Picked By The User (Or Already Given By Flags)
def _ask_pure_dirs(scan: RepoScan, settings: StarterSettings) -> tuple[str, ...] | None:
    if settings.pure_dirs or not scan.source_dirs:
        return settings.pure_dirs
    return ask_checkbox(
        "Select pure_dirs (no I/O imports allowed):",
        _dir_choices(scan),
        defaults=scan.candidate_pure_dirs,
    )


# [L2] shell_dirs Picked From The Dirs Not Already Chosen As Pure
def _ask_shell_dirs(
    scan: RepoScan, settings: StarterSettings, pure: tuple[str, ...] | None
) -> tuple[str, ...] | None:
    if pure is None or settings.shell_dirs:
        return settings.shell_dirs
    choices = tuple(choice for choice in _dir_choices(scan) if choice[0] not in pure)
    if not choices:
        return settings.shell_dirs
    defaults = tuple(name for name in scan.candidate_shell_dirs if name not in pure)
    return ask_checkbox(
        "Select shell_dirs (I/O adapters, CLIs, entry points):", choices, defaults=defaults
    )


# [L2] exhaustive_dirs, Tier-Tag Requirement (Skipped When A Flag Already Chose It), And Rule Levels
def _ask_toggles(
    *, has_dirs: bool, proposals: Mapping[str, str], tier_tags: bool | None
) -> ToggleAnswers:
    exhaustive = (
        ask_confirm("Require every source dir to be mapped (exhaustive_dirs)?")
        if has_dirs
        else True
    )
    tiers = ask_confirm(TIER_TAG_QUESTION) if tier_tags is None else tier_tags
    levels = _ask_levels(proposals)
    return ToggleAnswers(exhaustive, tiers, levels)


# [L3] One Confirmation For All Proposed Levels (Nothing Proposed Means Nothing Is Asked)
def _ask_levels(proposals: Mapping[str, str]) -> tuple[tuple[str, str], ...] | None:
    if not proposals:
        return ()
    accepted = ask_confirm("Write these proposed rule levels to [rules]?")
    if accepted is None:
        return None
    return tuple(sorted(proposals.items())) if accepted else ()


# [L3] (value, label) Choices For Every Detected Source Directory
def _dir_choices(scan: RepoScan) -> tuple[tuple[str, str], ...]:
    return tuple((name, name) for name in scan.source_dirs)


# [L0] setup's Summary Block: The Same Lines init Prints, Read From The Repo's Own topdown.toml
def setup_summary_lines(root_dir: Path) -> list[str]:
    scan = scan_repo_layout(root_dir)
    if not (root_dir / "topdown.toml").is_file():
        status = "not written by setup"
        absent = ["", "No topdown.toml here; `topdown init` writes one."]
    else:
        status, absent = "exists (kept)", []
    manifest = build_init_manifest(scan, status, StarterSettings())
    config = summary_config(root_dir, StarterSettings(), status)
    return [*absent, *coverage_summary_lines(config, manifest, scan.verify_notes)]


# [L1] The Summary Block init And setup Both Print: Verify Notes, Boundaries, Kept Settings, Skips
def coverage_summary_lines(
    config: TopdownConfig, manifest: dict[str, object], verify_notes: tuple[str, ...]
) -> list[str]:
    return [
        *verify_note_lines(verify_notes),
        *boundary_summary_lines(config),
        *kept_settings_lines(manifest),
        *skip_summary_lines(config),
    ]


# [L2] "Verify notes:" Block, Printed Only When Some Lockfile Or Config Note Exists
def verify_note_lines(notes: tuple[str, ...]) -> list[str]:
    if not notes:
        return []
    return ["", "Verify notes:", *(f"  {note}" for note in notes)]


# [L2] When An Existing topdown.toml Is Kept: Say So, And List The Scan Proposals It Lacks
def kept_settings_lines(manifest: dict[str, object]) -> list[str]:
    if manifest.get("proposals_applied") is not False:
        return []
    lines = ["", "Kept existing topdown.toml; its settings were not changed."]
    proposals = unapplied_proposals(manifest)
    if proposals:
        lines.append("  Not applied: " + "; ".join(proposals))
    return lines


# [L3] Scan Proposals That A Kept Config Does Not Take: Candidate Dirs, Rule Levels, Order
def unapplied_proposals(manifest: dict[str, object]) -> list[str]:
    boundaries = manifest.get("boundaries")
    boundary_map = boundaries if isinstance(boundaries, dict) else {}
    found = [
        f"{label} candidates {', '.join(map(str, boundary_map[key]))}"
        for key, label in CANDIDATE_LABELS
        if boundary_map.get(key)
    ]
    levels = manifest.get("proposed_levels")
    if isinstance(levels, dict) and levels:
        found.append(f"rule levels {', '.join(sorted(map(str, levels)))}")
    order = manifest.get("order")
    if isinstance(order, dict):
        found.append(f"detected order {order.get('proposed')} (not applied)")
    return found


# [L2] One Line Per Boundary Category (On Or Off, Then Its Entries); Says How To Turn Them On
def boundary_summary_lines(config: TopdownConfig) -> list[str]:
    lines = ["", "Boundaries:"]
    for row in boundary_coverage(config):
        state = "on" if row.active else "off"
        lines.append(f"  {row.category:<16}{state:<5}{', '.join(row.entries) or 'none'}")
    if not (config.boundaries.pure_dirs or config.boundaries.shell_dirs):
        lines.append(
            "  Boundary checks stay off until pure_dirs or shell_dirs is set in topdown.toml."
        )
    return lines


# [L2] Fixed Skips (Always On) And Config Exclusions, So Nothing Is Silently Left Out
def skip_summary_lines(config: TopdownConfig) -> list[str]:
    lines = ["", "Always skipped by the scan: " + ", ".join(fixed_skip_names())]
    lines.append("  The scan does not read .gitignore; ignored files are still checked.")
    if config.exclude_dirs:
        lines.append("  Excluded by topdown.toml (exclude_dirs): " + ", ".join(config.exclude_dirs))
    return lines


# [L2] The Config The Summary Describes: The Kept File When It Stays, Else The Starter Settings
def summary_config(root_dir: Path, settings: StarterSettings, toml_status: str) -> TopdownConfig:
    toml_path = root_dir / "topdown.toml"
    if toml_status.startswith("exists") and toml_path.is_file():
        config, _ = read_config_file(toml_path)
        return config
    config, _ = load_config_from_toml(build_starter_toml(settings), root_dir.as_posix())
    return config
