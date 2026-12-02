"""Where the hooks' approved config came from, named when it is stricter than the on-disk one.

Enforcement never changes here: the hooks already judge the stricter of the two configs. This
module only words the difference for a human, so a value the disk already sets is never hinted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.config_tighten import BLOCK_ON_RANK, HOOK_BUDGET_FLOOR_MS
from topdown.core.models import Violation
from topdown.core.rules.canon01_tiers import TIER_TAGS_OFF_HINT
from topdown.shell.base_config import BaseOrigin
from topdown.shell.git import is_git_ignored
from topdown.shell.hook_basis import HookBasis, order_notice

CONFIG_NAME = "topdown.toml"
IGNORED_PHRASE = "topdown.toml is git-ignored or not committed"
ORIGIN_PHRASES: dict[str, str] = {
    "base": "remote base",
    "trust": "trust copy",
    "defaults": "built-in defaults",
}
STRICTER_NOTICE = (
    "Topdown: stricter in the hooks and Stop (the approved config: {origin}) than in "
    "`topdown check` (the on-disk config): {items}; the hooks and Stop keep the approved values."
)
ITEM = "{label} {approved} (disk {disk})"
BASE_FIX = " Fix: a human merges an un-ignored topdown.toml into the base branch."
TRUST_FIX = " Fix: a human un-ignores and commits topdown.toml, then runs `topdown trust`."
BASE_MISSING_PHRASE = "remote base, which does not hold the governing topdown.toml"
ORDER_ORIGIN_TAIL = " The approved order comes from: {origin}."
OFF_HINT_TAIL = " or set " + TIER_TAGS_OFF_HINT
COMPLEXITY_RANK = {"off": 0, "advisory": 1, "error": 2}
LOWER_IS_STRICTER = ("max_function_lines", "max_nesting_depth", "max_complexity")


# [L1] One Line Per Setting The Approved Config Holds Stricter Than The Disk (Empty If Equal)
def stricter_than_disk_notes(basis: HookBasis, root: Path) -> tuple[str, ...]:
    if basis.origin == "same":
        return ()
    differences = _differences(basis.baseline, basis.current)
    order = order_notice(basis)
    if not differences and not order:
        return ()
    ignored = basis.origin == "defaults" and is_git_ignored(root, CONFIG_NAME)
    phrase = origin_phrase(basis.origin, config_ignored=ignored)
    if basis.origin == "base" and basis.baseline.root_posix != basis.current.root_posix:
        phrase = BASE_MISSING_PHRASE  # Why: the base holds an outer config, not the governing one
    fix = BASE_FIX if basis.origin == "base" else TRUST_FIX
    lines = [order + ORDER_ORIGIN_TAIL.format(origin=phrase) + fix] if order else []
    if differences:  # Why: one line per edit, however many settings differ
        items = ", ".join(
            ITEM.format(label=label, approved=approved, disk=disk)
            for label, approved, disk in differences
        )
        lines.append(STRICTER_NOTICE.format(origin=phrase, items=items) + fix)
    return tuple(lines)


# [L3] The Findings With The Tier "set it false" Hint Dropped When The Disk Already Sets It False
# But The Approved Config Still Requires Tags (The Hint Would Name A Value Already Set)
def without_spent_tier_hint(
    findings: Sequence[Violation], basis: HookBasis
) -> tuple[Violation, ...]:
    spent = basis.baseline.thresholds.require_tier_tags and not (
        basis.current.thresholds.require_tier_tags
    )
    if not spent:
        return tuple(findings)
    return tuple(
        replace(entry, message=entry.message.replace(OFF_HINT_TAIL, ""))
        if OFF_HINT_TAIL in entry.message
        else entry
        for entry in findings
    )


# [L2] (Label, Approved Value, Disk Value) For Each Setting Where The Approved One Is Stricter
def _differences(approved: TopdownConfig, disk: TopdownConfig) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    if approved.thresholds.require_tier_tags and not disk.thresholds.require_tier_tags:
        found.append(("require_tier_tags", "true", "false"))
    for name in LOWER_IS_STRICTER:
        theirs, mine = getattr(approved.thresholds, name), getattr(disk.thresholds, name)
        if theirs < mine:
            found.append((name, str(theirs), str(mine)))
    modes = (approved.thresholds.complexity_mode, disk.thresholds.complexity_mode)
    if COMPLEXITY_RANK.get(modes[0], 0) > COMPLEXITY_RANK.get(modes[1], 0):
        found.append(("complexity_mode", modes[0], modes[1]))
    return [*found, *_hook_differences(approved, disk)]


# [L3] The [hook] Settings Where The Approved Table Is Stricter Than The Disk's
def _hook_differences(approved: TopdownConfig, disk: TopdownConfig) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    theirs, mine = approved.hook, disk.hook
    if BLOCK_ON_RANK[theirs.block_on] > BLOCK_ON_RANK[mine.block_on]:
        found.append(("[hook] block_on", theirs.block_on, mine.block_on))
    if max(theirs.budget_ms, HOOK_BUDGET_FLOOR_MS) > mine.budget_ms:
        found.append(("[hook] budget_ms", str(theirs.budget_ms), str(mine.budget_ms)))
    if theirs.log and not mine.log:
        found.append(("[hook] log", "true", "false"))
    return found


# [L3] The Phrase For The Approved Config's Origin; An Ignored topdown.toml Names Itself
def origin_phrase(origin: BaseOrigin, *, config_ignored: bool) -> str:
    if origin == "defaults" and config_ignored:
        return IGNORED_PHRASE
    return ORIGIN_PHRASES.get(origin, "approved config")
