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
from topdown.shell.git import blob_text, git_root_of, is_git_ignored
from topdown.shell.hook_basis import HookBasis, order_notice

CONFIG_NAME = "topdown.toml"
IGNORED_PHRASE = "topdown.toml is git-ignored or not committed"
ORIGIN_PHRASES: dict[str, str] = {
    "base": "remote base",
    "trust": "trust copy",
    "defaults": "built-in defaults",
}
SOURCE_PHRASES: dict[str, str] = {
    "remote": "remote base",
    "trust": "trust copy",
    "head": "last commit (HEAD)",
}
STRICTER_NOTICE = (
    "Topdown: stricter in the hooks and Stop (the approved config: {origin}) than in "
    "`topdown check` (the on-disk config): {items}; the hooks and Stop keep the approved values."
)
ITEM = "{label} {approved} (disk {disk})"
FAMILIES_ITEM = "the approved config also differs in: {families} (the hooks judge under both)"
FAMILY_FIELDS = ("boundaries", "rules", "thresholds", "exclude_dirs", "paths")
BASE_FIX = " Fix: a human merges {the_file} into the base branch."
TRUST_FIX = " Fix: a human {unignore}commits topdown.toml, then runs `topdown trust`."
HEAD_FIX = " Fix: a human {unignore}commits topdown.toml."
UNIGNORE = "un-ignores and "
UNIGNORED_FILE = "an un-ignored topdown.toml"
PLAIN_FILE = "topdown.toml"
BASE_MISSING_PHRASE = "{phrase}, which does not hold the governing topdown.toml"
ORDER_ORIGIN_TAIL = " The approved order comes from: {origin}."
OFF_HINT_TAIL = " or set " + TIER_TAGS_OFF_HINT
COMPLEXITY_RANK = {"off": 0, "advisory": 1, "error": 2}
LOWER_IS_STRICTER = ("max_function_lines", "max_nesting_depth", "max_complexity")


# [L1] One Line Per Setting The Approved Config Holds Stricter Than The Disk (Empty If Equal)
def stricter_than_disk_notes(basis: HookBasis, root: Path) -> tuple[str, ...]:
    if basis.origin == "same":
        return ()
    differences = _differences(basis.baseline, basis.current)
    families = _other_families(basis.baseline, basis.current, differences)
    order = order_notice(basis)
    if not differences and not families and not order:
        return ()
    phrase, fix = _origin_text(basis, root)
    lines = [order + ORDER_ORIGIN_TAIL.format(origin=phrase) + fix] if order else []
    items = [
        ITEM.format(label=label, approved=approved, disk=disk)
        for label, approved, disk in differences
    ]
    if families:  # Why: never silent when the hooks judge under two configs (same equality)
        items.append(FAMILIES_ITEM.format(families=", ".join(families)))
    if items:  # Why: one line per edit, however many settings differ
        lines.append(STRICTER_NOTICE.format(origin=phrase, items=", ".join(items)) + fix)
    return tuple(lines)


# [L2] The Origin Phrase And The Fix Sentence For The Real Source Of The Approved Config
def _origin_text(basis: HookBasis, root: Path) -> tuple[str, str]:
    ignored = is_git_ignored(root, CONFIG_NAME)
    unignore = UNIGNORE if ignored else ""
    source = basis.base.source
    phrase = origin_phrase(
        basis.origin, config_ignored=ignored or _is_uncommitted(root), source=source
    )
    if basis.origin == "base" and basis.baseline.root_posix != basis.current.root_posix:
        phrase = BASE_MISSING_PHRASE.format(phrase=phrase)  # Why: the base holds an outer config
    if basis.origin == "base" and source == "remote":
        return phrase, BASE_FIX.format(the_file=UNIGNORED_FILE if ignored else PLAIN_FILE)
    if basis.origin == "base" and source == "head":
        return phrase, HEAD_FIX.format(unignore=unignore)
    return phrase, TRUST_FIX.format(unignore=unignore)


# [L3] Whether A topdown.toml Sits On Disk At ROOT That No Commit Holds (Not Ignored)
def _is_uncommitted(root: Path) -> bool:
    top = git_root_of(root)
    if top is None or not (root / CONFIG_NAME).is_file():
        return False
    try:
        rel = (root.resolve().relative_to(top.resolve()) / CONFIG_NAME).as_posix()
    except ValueError:
        return False
    return blob_text(top, "HEAD", rel) is None


# [L3] The Config Families (Not Named Settings) Where The Two Resolved Configs Differ; Thresholds
# Count Only When A Named Setting Does Not Already Say So And The Disk Is Not Merely Stricter
def _other_families(
    approved: TopdownConfig, disk: TopdownConfig, named: list[tuple[str, str, str]]
) -> list[str]:
    families = [name for name in FAMILY_FIELDS if getattr(approved, name) != getattr(disk, name)]
    known = {
        name: getattr(disk.thresholds, name)
        for name in (
            "require_tier_tags",
            "allow_loop_index_names",
            "complexity_mode",
            *LOWER_IS_STRICTER,
        )
    }
    disk_only_stricter = replace(approved.thresholds, **known) == disk.thresholds
    threshold_named = any(not label.startswith("[hook]") for label, _, _ in named)
    if threshold_named or disk_only_stricter:
        return [name for name in families if name != "thresholds"]
    return families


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
    if disk.thresholds.allow_loop_index_names and not approved.thresholds.allow_loop_index_names:
        found.append(("allow_loop_index_names", "false", "true"))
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


# [L3] The Phrase For The Approved Config's Origin; An Ignored Or Uncommitted topdown.toml Names
# Itself; A Base Tree Read From A Trust Commit Or HEAD Is Not Called The Remote Base
def origin_phrase(origin: BaseOrigin, *, config_ignored: bool, source: str = "remote") -> str:
    if origin == "defaults" and config_ignored:
        return IGNORED_PHRASE
    if origin == "base":
        return SOURCE_PHRASES.get(source, ORIGIN_PHRASES["base"])
    return ORIGIN_PHRASES.get(origin, "approved config")
