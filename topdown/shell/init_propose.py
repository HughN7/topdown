"""Interactive boundary, threshold, and rule-family proposals for `topdown init`."""

from __future__ import annotations

from dataclasses import replace
from typing import NamedTuple

from topdown.core.config import KNOWN_RULE_KEYS
from topdown.shell.init_scan import RepoScan
from topdown.shell.init_toml import StarterSettings
from topdown.shell.prompts import ask_checkbox, ask_confirm

RULE_FAMILIES = tuple(sorted(key for key in KNOWN_RULE_KEYS if "/" not in key))


class ToggleAnswers(NamedTuple):
    """Answers to the three yes/no style questions asked after the directory choices."""

    exhaustive: bool | None
    tiers: bool | None
    disabled: tuple[str, ...] | None


# [L0] Interactive Boundary/Threshold/Rule Proposals (Detected Dirs Are Defaults, Never Silent)
def propose_settings(
    scan: RepoScan, settings: StarterSettings, *, force: bool
) -> StarterSettings | None:
    if (scan.root_dir / "topdown.toml").exists() and not force:
        return settings
    pure = _ask_pure_dirs(scan, settings)
    shell = _ask_shell_dirs(scan, settings, pure)
    if pure is None or shell is None:
        return None
    answers = _ask_toggles(has_dirs=bool(pure or shell))
    if None in answers:
        return None
    return replace(
        settings,
        pure_dirs=pure,
        shell_dirs=shell,
        exhaustive_dirs=bool(answers.exhaustive),
        require_tier_tags=bool(answers.tiers),
        disabled_rules=answers.disabled or (),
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


# [L2] exhaustive_dirs, Tier-Tag Requirement, And Rule Families To Opt Out Of
def _ask_toggles(*, has_dirs: bool) -> ToggleAnswers:
    exhaustive = (
        ask_confirm("Require every source dir to be mapped (exhaustive_dirs)?")
        if has_dirs
        else True
    )
    tiers = ask_confirm("Require [L0]-[L3] tier tags on every function?")
    disabled = ask_checkbox("Opt out of any rule families? (default: none)", _rule_choices())
    return ToggleAnswers(exhaustive, tiers, disabled)


# [L3] (value, label) Choices For Every Detected Source Directory
def _dir_choices(scan: RepoScan) -> tuple[tuple[str, str], ...]:
    return tuple((name, name) for name in scan.source_dirs)


# [L3] Checkbox Choices For Opting Out Of Rule Families
def _rule_choices() -> tuple[tuple[str, str], ...]:
    return tuple((rule, rule) for rule in RULE_FAMILIES)
