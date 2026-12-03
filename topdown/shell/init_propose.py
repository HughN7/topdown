"""Interactive boundary, threshold, and proposed-rule-level confirmations for `topdown init`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from topdown.core.boundary_coverage import coverage_lines
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_order import DEFAULT_ORDER, OrderDirection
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


PURE_QUESTION = "Select pure_dirs (no I/O imports allowed):"
SHELL_QUESTION = "Select shell_dirs (I/O adapters, CLIs, entry points):"
EXHAUSTIVE_QUESTION = "Require every source dir to be mapped (exhaustive_dirs)?"
ORDER_QUESTION = "Order direction for CANON-01/order"
ALL_KEYS = frozenset(
    {
        "pure_dirs",
        "shell_dirs",
        "exhaustive_dirs",
        "require_tier_tags",
        "order",
        "allow_loop_index_names",
    }
)


class _Cancelled(Exception):
    """A prompt came back cancelled (Ctrl-C or EOF); nothing has been written yet."""


class DirHints(NamedTuple):
    """Folder choices offered for pure_dirs and shell_dirs, and the ones their names suggest."""

    source_dirs: tuple[str, ...] = ()
    candidate_pure_dirs: tuple[str, ...] = ()
    candidate_shell_dirs: tuple[str, ...] = ()


class ConfigAnswers(NamedTuple):
    """One value per onboarding question; None is not asked (or not given)."""

    pure_dirs: tuple[str, ...] | None = None
    shell_dirs: tuple[str, ...] | None = None
    exhaustive_dirs: bool | None = None
    require_tier_tags: bool | None = None
    order: OrderDirection | None = None
    allow_loop_index_names: bool | None = None


class ConfigDefaults(NamedTuple):
    """What Enter means for the yes/no and order questions, and how the order note reads."""

    tier_tags: bool = False
    loop_names: bool = True
    order: OrderDirection = DEFAULT_ORDER
    order_note: str = "callers-first is the default"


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
    excluded = _ask_agent_folders(scan)
    if excluded is None:
        return None
    proposed = proposed_order(scan)
    answers = ask_config_answers(
        DirHints(scan.source_dirs, scan.candidate_pure_dirs, scan.candidate_shell_dirs),
        ALL_KEYS,
        ConfigAnswers(
            pure_dirs=settings.pure_dirs or None,
            shell_dirs=settings.shell_dirs or None,
            require_tier_tags=tier_tags,
            allow_loop_index_names=loop_names,
        ),
        ConfigDefaults(order=proposed, order_note=f"existing code suggests {proposed}"),
    )
    levels = _ask_levels(proposed_levels(scan)) if answers is not None else None
    if answers is None or levels is None:
        return None
    return replace(
        settings,
        pure_dirs=answers.pure_dirs or (),
        shell_dirs=answers.shell_dirs or (),
        exclude_dirs=tuple(dict.fromkeys((*settings.exclude_dirs, *excluded))),
        exhaustive_dirs=answers.exhaustive_dirs is not False,
        require_tier_tags=bool(answers.require_tier_tags),
        allow_loop_index_names=bool(answers.allow_loop_index_names),
        rule_levels=levels,
        order=answers.order or DEFAULT_ORDER,
    )


# [L1] The Config Questions Init And Setup Share, In One Order: pure_dirs, shell_dirs,
# exhaustive_dirs (Only When A Dir Was Chosen), Tier Tags, Order, Loop Names. `wanted` limits which
# are asked; a `preset` value is used without asking. None back means the user cancelled
def ask_config_answers(
    hints: DirHints, wanted: frozenset[str], preset: ConfigAnswers, defaults: ConfigDefaults
) -> ConfigAnswers | None:
    try:
        pure, shell, exhaustive = _ask_boundaries(hints, wanted, preset)
        tags, order, names = _ask_choices(wanted, preset, defaults)
    except _Cancelled:
        return None
    return ConfigAnswers(pure, shell, exhaustive, tags, order, names)


# [L2] pure_dirs, shell_dirs And (When Any Dir Was Chosen) exhaustive_dirs; Raises _Cancelled
def _ask_boundaries(
    hints: DirHints, wanted: frozenset[str], preset: ConfigAnswers
) -> tuple[tuple[str, ...] | None, tuple[str, ...] | None, bool | None]:
    pure = shell = None
    if "pure_dirs" in wanted:
        pure = _ask_dirs(
            preset.pure_dirs, PURE_QUESTION, hints.source_dirs, hints.candidate_pure_dirs
        )
    if "shell_dirs" in wanted:
        taken = pure or ()
        shell = _ask_dirs(
            preset.shell_dirs,
            SHELL_QUESTION,
            tuple(name for name in hints.source_dirs if name not in taken),
            tuple(name for name in hints.candidate_shell_dirs if name not in taken),
        )
    if {"pure_dirs", "shell_dirs"} <= wanted and not (pure or shell):
        print(NO_BOUNDARIES_NOTE)
    exhaustive = preset.exhaustive_dirs
    if "exhaustive_dirs" in wanted and exhaustive is None and (pure or shell):
        exhaustive = ask_confirm(EXHAUSTIVE_QUESTION)
        if exhaustive is None:
            raise _Cancelled
    return pure, shell, exhaustive


# [L2] Tier Tags, Order And Loop Names; Raises _Cancelled
def _ask_choices(
    wanted: frozenset[str], preset: ConfigAnswers, defaults: ConfigDefaults
) -> tuple[bool | None, OrderDirection | None, bool | None]:
    tags = order = names = None
    if "require_tier_tags" in wanted:
        tags = _ask_flag(preset.require_tier_tags, TIER_TAG_QUESTION, defaults.tier_tags)
    order = preset.order
    if "order" in wanted and order is None:
        order = ask_order_direction(defaults.order_note, defaults.order)
        if order is None:
            raise _Cancelled
    if "allow_loop_index_names" in wanted:
        names = _ask_flag(preset.allow_loop_index_names, LOOP_NAME_QUESTION, defaults.loop_names)
    return tags, order, names


# [L3] One directory question: given by a flag -> that; no folders -> (); else the user's pick
def _ask_dirs(
    preset: tuple[str, ...] | None,
    question: str,
    choices: tuple[str, ...],
    defaults: tuple[str, ...],
) -> tuple[str, ...]:
    if preset or not choices:
        return preset or ()
    picked = ask_checkbox(question, tuple((name, name) for name in choices), defaults=defaults)
    if picked is None:
        raise _Cancelled
    return picked


# [L3] One yes/no question: given by a flag -> that; else Enter means `default`
def _ask_flag(preset: bool | None, question: str, default: bool) -> bool:
    if preset is not None:
        return preset
    answer = ask_confirm(question, default=default)
    if answer is None:
        raise _Cancelled
    return answer


# [L2] Order Direction Picked By The User (The Detected Direction Is The Default)
def ask_order(scan: RepoScan) -> OrderDirection | None:
    proposed = proposed_order(scan)
    return ask_order_direction(f"existing code suggests {proposed}", proposed)


# [L3] The order prompt with its note in the parentheses; None when cancelled
def ask_order_direction(note: str, default: OrderDirection) -> OrderDirection | None:
    picked = ask_select(f"{ORDER_QUESTION} ({note}):", ORDER_CHOICES, default=default)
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


# [L3] One Confirmation For All Proposed Levels (Nothing Proposed Means Nothing Is Asked)
def _ask_levels(proposals: Mapping[str, str]) -> tuple[tuple[str, str], ...] | None:
    if not proposals:
        return ()
    accepted = ask_confirm("Write these proposed rule levels to [rules]?")
    if accepted is None:
        return None
    return tuple(sorted(proposals.items())) if accepted else ()


WRITTEN_BY_SETUP = "exists (written by setup)"


# [L0] setup's Summary: The Config On Disk And The Lockfile Notes Only (It Never Runs The Repo Scan)
def setup_summary_lines(root_dir: Path, toml_written: bool = False) -> list[str]:
    notes = discover_verify_notes(root_dir)
    if (root_dir / "topdown.toml").is_file():
        status = WRITTEN_BY_SETUP if toml_written else "exists (kept)"
        return summary_block(root_dir, status, StarterSettings(), notes)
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
    headline = (
        "topdown.toml was written by this setup run."
        if toml_status == WRITTEN_BY_SETUP
        else "Kept existing topdown.toml; its settings were not changed."
    )
    lines = [
        "",
        headline,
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
