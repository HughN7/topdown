"""Interactive boundary, threshold, and proposed-rule-level confirmations for `topdown init`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import NamedTuple

from topdown.core.config_order import OrderDirection
from topdown.shell.init_scan import RepoScan, proposed_levels, proposed_order
from topdown.shell.init_toml import TIER_TAG_QUESTION, StarterSettings
from topdown.shell.prompts import ask_checkbox, ask_confirm, ask_select

ORDER_CHOICES = (
    ("callers-first", "callers-first: callers above the helpers they call"),
    ("callees-first", "callees-first: helpers above their callers"),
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
