"""Interactive boundary, threshold, and proposed-rule-level confirmations for `topdown init`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from topdown.core.boundary_coverage import coverage_lines
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_order import OrderDirection
from topdown.core.rule_levels import rule_level
from topdown.shell.discovery import is_supported_target
from topdown.shell.init_scan import (
    RepoScan,
    fixed_skip_names,
    proposed_levels,
    proposed_order,
)
from topdown.shell.init_toml import (
    LOOP_NAME_QUESTION,
    TIER_TAG_QUESTION,
    StarterSettings,
    build_starter_toml,
)
from topdown.shell.prompts import ask_checkbox, ask_confirm, ask_select
from topdown.shell.verify_discovery import discover_verify_notes
from topdown.shell.workspace_config import read_config_file

ORDER_CHOICES = (
    ("callers-first", "callers-first: callers above the helpers they call"),
    ("callees-first", "callees-first: helpers above their callers"),
)
# Agent tool folders not already skipped by default; offered for exclusion in interactive init.
# .claude, .codex and .cursor are skipped by default already (discovery.SKIP_DIRS), so not offered.
AGENT_FOLDER_CANDIDATES = (".agents", ".gemini", ".opencode", ".windsurf", ".superpowers")
CANDIDATE_LABELS = (("candidate_pure_dirs", "pure_dirs"), ("candidate_shell_dirs", "shell_dirs"))
BOUNDARIES_OFF_NOTE = (
    "Boundary checks stay off until pure_dirs or shell_dirs is set in topdown.toml."
)
NO_BOUNDARIES_NOTE = (
    "No pure_dirs or shell_dirs chosen, so boundaries stay off "
    "(no CANON-02 boundary checks). "
    "Set them in topdown.toml later to turn boundaries on."
)


class ToggleAnswers(NamedTuple):
    """Answers to the yes/no questions asked after the directory choices; None means cancelled."""

    exhaustive: bool | None
    tiers: bool | None
    loop_names: bool | None
    levels: tuple[tuple[str, str], ...] | None


# [L0] Interactive Boundary/Tier/Level Proposals (Detected Dirs Are Defaults, Never Silent)
def propose_settings(
    scan: RepoScan,
    settings: StarterSettings,
    *,
    force: bool,
    tier_tags: bool | None = None,
    loop_names: bool | None = None,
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
        has_dirs=bool(pure or shell),
        proposals=proposed_levels(scan),
        tier_tags=tier_tags,
        loop_names=loop_names,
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
        allow_loop_index_names=bool(answers.loop_names),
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
        label = (
            f"{name}/ stops checking this folder in topdown check; hooks and Stop keep checking "
            f"until a human approves this config ({count} source file(s) now checked)"
        )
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


# [L2] exhaustive_dirs, Tier-Tag Requirement And Loop Index Names (Each Skipped When A Flag Chose
# It), And Rule Levels
def _ask_toggles(
    *,
    has_dirs: bool,
    proposals: Mapping[str, str],
    tier_tags: bool | None,
    loop_names: bool | None,
) -> ToggleAnswers:
    exhaustive = (
        ask_confirm("Require every source dir to be mapped (exhaustive_dirs)?")
        if has_dirs
        else True
    )
    tiers = ask_confirm(TIER_TAG_QUESTION, default=False) if tier_tags is None else tier_tags
    names = ask_confirm(LOOP_NAME_QUESTION, default=True) if loop_names is None else loop_names
    levels = _ask_levels(proposals)
    return ToggleAnswers(exhaustive, tiers, names, levels)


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


# [L0] setup's Summary: The Config On Disk And The Lockfile Notes Only (It Never Runs The Repo Scan)
def setup_summary_lines(root_dir: Path) -> list[str]:
    notes = discover_verify_notes(root_dir)
    if (root_dir / "topdown.toml").is_file():
        return summary_block(root_dir, "exists (kept)", StarterSettings(), notes)
    absent = "No topdown.toml here; `topdown init` writes one."
    return [absent, *summary_block(root_dir, "not written by setup", StarterSettings(), notes)]


# [L1] The Block init And setup Print After Their Report: Notes, Boundaries, Config Status, Skips
def summary_block(
    root_dir: Path,
    toml_status: str,
    settings: StarterSettings,
    verify_notes: tuple[str, ...],
    *,
    proposals: dict[str, object] | None = None,
) -> list[str]:
    config, read_error = summary_config(root_dir, settings, toml_status)
    if read_error is not None:
        unreadable = ["", f"Existing topdown.toml cannot be read: {read_error}"]
        return [*verify_note_lines(verify_notes), *unreadable, *skip_summary_lines(config)]
    lines = [*verify_note_lines(verify_notes), "", "Boundaries:"]
    lines.extend(f"  {line}" for line in coverage_lines(config))
    if not (config.boundaries.pure_dirs or config.boundaries.shell_dirs):
        lines.append(f"  {BOUNDARIES_OFF_NOTE}")
    lines.extend(config_status_lines(config, toml_status, proposals))
    return [*lines, *skip_summary_lines(config)]


# [L2] "Verify notes:" Block, Printed Only When Some Lockfile Or Config Note Exists
def verify_note_lines(notes: tuple[str, ...]) -> list[str]:
    if not notes:
        return []
    return ["", "Verify notes:", *(f"  {note}" for note in notes)]


# [L2] A Kept topdown.toml Is Said Unchanged, With Proposals Not Applied; A New One Lists Candidates
def config_status_lines(
    config: TopdownConfig, toml_status: str, proposals: dict[str, object] | None
) -> list[str]:
    if not toml_status.startswith("exists"):
        pairs = _candidate_pairs(config, proposals)
        if not pairs:
            return []
        listed = "; ".join(f"{label} {names}" for label, names in pairs)
        return ["", f"Candidates not applied (confirm before enabling): {listed}"]
    lines = [
        "",
        "Kept existing topdown.toml; its settings were not changed.",
        "  The hooks judge under the approved config; `topdown config show` lists both.",
    ]
    if proposals is None:
        lines.append("  Proposals: run `topdown init --dry-run` to preview them.")
        return lines
    unapplied = [
        *(f"candidates {label} {names}" for label, names in _candidate_pairs(config, proposals)),
        *_level_items(config, proposals),
        *_order_items(config, proposals),
    ]
    if unapplied:
        lines.append("  Not applied: " + "; ".join(unapplied))
    return lines


# [L3] (label, names) For Each Candidate Dir Kind The Config Does Not Already Set
def _candidate_pairs(
    config: TopdownConfig, manifest: dict[str, object] | None
) -> list[tuple[str, str]]:
    boundaries = (manifest or {}).get("boundaries")
    boundary_map = boundaries if isinstance(boundaries, dict) else {}
    taken = {*config.boundaries.pure_dirs, *config.boundaries.shell_dirs}
    pairs: list[tuple[str, str]] = []
    for key, label in CANDIDATE_LABELS:
        names = [str(name) for name in boundary_map.get(key) or () if name not in taken]
        if names:
            pairs.append((label, ", ".join(names)))
    return pairs


# [L3] One "rule levels" Item: Proposed Levels Whose Effective Kept Level Differs (rule/category)
def _level_items(config: TopdownConfig, manifest: dict[str, object]) -> list[str]:
    levels = manifest.get("proposed_levels")
    if not isinstance(levels, dict):
        return []
    differing: list[str] = []
    for key, row in levels.items():
        rule, _, category = str(key).partition("/")
        kept = rule_level(rule, category or None, config.rules.overrides)
        if isinstance(row, dict) and kept != row.get("level"):
            differing.append(str(key))
    return [f"rule levels {', '.join(sorted(differing))}"] if differing else []


# [L3] One "detected order" Item, Only When The Detected Order Differs From The Kept Order
def _order_items(config: TopdownConfig, manifest: dict[str, object]) -> list[str]:
    order = manifest.get("order")
    if not isinstance(order, dict) or order.get("proposed") == config.order:
        return []
    return [f"detected order {order.get('proposed')} (not applied)"]


# [L2] Fixed Skips (Always On) And Config Exclusions, So Nothing Is Silently Left Out
def skip_summary_lines(config: TopdownConfig) -> list[str]:
    lines = ["", "Always skipped by the scan: " + ", ".join(fixed_skip_names())]
    lines.append("  The scan does not read .gitignore; ignored files are still checked.")
    if config.exclude_dirs:
        lines.append("  Excluded by topdown.toml (exclude_dirs): " + ", ".join(config.exclude_dirs))
    return lines


# [L2] The Config The Summary Describes, And Why It Could Not Be Read (None When It Was)
def summary_config(
    root_dir: Path, settings: StarterSettings, toml_status: str
) -> tuple[TopdownConfig, str | None]:
    toml_path = root_dir / "topdown.toml"
    if toml_status.startswith("exists") and toml_path.is_file():
        return read_config_file(toml_path)
    config, _ = load_config_from_toml(build_starter_toml(settings), root_dir.as_posix())
    return config, None
