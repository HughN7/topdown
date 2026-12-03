"""Pure move classifiers: plain before/after data in, `Move` lists out (lane A1).

Every function here reads its inputs and returns a list. Nothing touches git, the disk or the
environment; the shell readers in `topdown/shell/audit_git.py` build the inputs.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import NamedTuple

from topdown.core.audit.models import (
    AuditBlock,
    Move,
    MoveKind,
    NotCovered,
    RefMove,
    WaiverSighting,
)
from topdown.core.bands import BAND_NAMES, BandConfig, arity_limit, band_for
from topdown.core.config import (
    BOUNDARY_BOOL_KEYS,
    BOUNDARY_LIST_KEYS,
    BoundaryConfig,
    PathOverride,
    ThresholdConfig,
    TopdownConfig,
)
from topdown.core.config_layer import COMPLEXITY_MODE_LEVELS
from topdown.core.config_overrides import config_for_path
from topdown.core.config_tighten import BLOCK_ON_RANK
from topdown.core.hook_config import HookConfig
from topdown.core.rule_levels import RuleValue, rule_level
from topdown.core.rule_table import ROWS_BY_KEY
from topdown.core.trust_point import parse_trust

CONFIG_PATH = "topdown.toml"
TRUST_PATH = ".topdown/trust.toml"
# A leading slash makes the match a whole path component, at any depth (`x.claude` never matches).
SETTINGS_TAILS = (
    "/.claude/settings.json",
    "/.claude/settings.local.json",
    "/.agents/hooks.json",
    "/.opencode/plugins/topdown.js",
    "/opencode.json",
    "/opencode.jsonc",
)
FETCH_REASONS = ("fetch", "pull")
# `git clone` writes this reason for each remote-tracking ref it creates (for example origin/HEAD).
CLONE_REASON = "clone: from "
NAMES_SHOWN = 5
OVERRIDE_DETAIL = "{detail} (via [[overrides]] for {scope})"
LEVEL_LOOSENED = "level {key}: {old} -> {new}"
TIER_TAGS_LOOSENED = "require_tier_tags: true -> false"
LOOP_NAMES_LOOSENED = "allow_loop_index_names: false -> true"
COMPLEXITY_LOOSENED = "max_complexity: {old} -> {new}"
COMPLEXITY_MODE_LOOSENED = "complexity_mode: {old} -> {new}"
BAND_LOOSENED = "band {subject}: target {old_target} -> {new_target}, max {old_max} -> {new_max}"
ARITY_LOOSENED = "max_arity {language}: {old} -> {new}"
HOOK_BLOCK_ON_LOOSENED = "hook block_on: {old} -> {new}"
HOOK_BUDGET_LOOSENED = "hook budget_ms: {old} -> {new}"
HOOK_LOG_LOOSENED = "hook.log: true -> false"
BOUNDARY_ENTRY_LOST = "{key} lost {entry}"
BOUNDARY_FLAG_OFF = "{key}: true -> false"
LAYERS_LOOSENED = "layers no longer forbids {lower} importing {upper}"
FORBID_LOST = "forbid lost {source} -> {target}"
FORBID_ALLOW_GAINED = "forbid {source} -> {target} gained allow entries"
EXCLUDE_GAINED = "exclude_dirs gained {entry}"
UNLOGGED_HEAD = "ref moves not checked for {count} {noun}{plural} with no reflog"
UNLOGGED_GAP = "{head} ({why}): {listed}"
UNLOGGED_MORE = ", and {extra} more"
REF_MOVE_DETAIL = "{old} -> {new} ({reason})"
TRUST_MOVED_DETAIL = "{before} -> {after}"
TRUST_DELETED_DETAIL = "trust point deleted"
ROOT_DELETED_DETAIL = "topdown.toml deleted; built-in defaults apply now"
NESTED_DELETED_DETAIL = "{path} deleted; the config above it applies now"
GENERATED_DETAIL = "gained a @generated marker since the commit"
CLEARED_DETAIL = "{why} and {rule} finding at {place} cleared in the same change"
CONFIG_PHRASE = "{subject} loosened"
WAIVER_PHRASE = "waiver {detail}"
LEVEL_RANK: dict[str, int] = {"off": 0, "warn": 1, "block": 2}
PROBE_PATH = "probe"
WAIVER_MOVE_KINDS = ("waiver_added", "waiver_moved")


# [L0] Waiver Keys Added Or Moved (Same Key, Different Symbol) Between The Since Blob And Disk
def waiver_moves(before: Sequence[WaiverSighting], after: Sequence[WaiverSighting]) -> list[Move]:
    """Compare waiver sightings at `--since` with the current ones, one (path, key) group at a time.

    Keys are the `waiver_key` text the caller built (see `topdown/core/report/waiver_gate.py`).
    A sighting that has no twin on the same symbol is an addition when the count went up, and a
    move (F11) when the same key now sits on a different symbol.
    """
    before_groups = _sightings_by_group(before)
    moves: list[Move] = []
    for group, now in _sightings_by_group(after).items():
        moves.extend(_group_moves(before_groups.get(group, []), now))
    return _sorted(moves)


# [L1] Sightings Grouped By (Path, Key), Each Group In Line Order
def _sightings_by_group(
    sightings: Iterable[WaiverSighting],
) -> dict[tuple[str, str], list[WaiverSighting]]:
    groups: defaultdict[tuple[str, str], list[WaiverSighting]] = defaultdict(list)
    for sighting in sorted(sightings, key=lambda item: (item.path, item.line)):
        groups[(sighting.path, sighting.key)].append(sighting)
    return groups


# [L1] Moves For One (Path, Key): Same-Symbol Pairs Are Settled, Leftovers Pair Up Or Are Added
def _group_moves(was: Sequence[WaiverSighting], now: Sequence[WaiverSighting]) -> list[Move]:
    shared = Counter(item.symbol for item in was) & Counter(item.symbol for item in now)
    left_was = _unmatched(was, shared)
    left_now = _unmatched(now, shared)
    moves = [
        Move(
            "waiver_moved",
            new.path,
            f"{new.path}:{new.line}",
            f"{new.key} moved from {_symbol_label(old.symbol)} to {_symbol_label(new.symbol)}",
        )
        for old, new in zip(left_was, left_now)
    ]
    moves += [
        Move(
            "waiver_added",
            item.path,
            f"{item.path}:{item.line}",
            f"{item.key} added on {_symbol_label(item.symbol)}",
        )
        for item in left_now[len(left_was) :]
    ]
    return moves


# [L2] The Sightings Left After Removing One Match Per Shared Symbol (Line Order Kept)
def _unmatched(
    sightings: Sequence[WaiverSighting], shared: Mapping[str, int]
) -> list[WaiverSighting]:
    budget = Counter(shared)
    left: list[WaiverSighting] = []
    for item in sightings:
        if budget[item.symbol] > 0:
            budget[item.symbol] -= 1
        else:
            left.append(item)
    return left


# [L3] A Symbol's Name, Or Words For The Module Level When It Has None
def _symbol_label(symbol: str) -> str:
    return symbol or "module level"


# [L0] Config Loosening Or Deletion Between The Config At Since And The Config On Disk
# Why: `path` files the moves under a nested topdown.toml's own path; the root one is the default.
def config_moves(
    before_cfg: TopdownConfig | None,
    after_cfg: TopdownConfig | None,
    _before_text: str | None,
    _after_text: str | None,
    *,
    path: str = CONFIG_PATH,
) -> list[Move]:
    """`None` config means no config file.

    The raw texts are not read: a config can also come from a workspace root, so whether a file
    exists is decided from the parsed configs, and every value compared is on those. No config at
    `--since` is compared against the built-in defaults, which is what the hooks would have used.
    """
    if after_cfg is None:
        return _deleted_moves(before_cfg, path)
    baseline = TopdownConfig() if before_cfg is None else before_cfg
    moves = _looser_items(baseline, after_cfg)
    for entry in after_cfg.overrides:
        if entry in baseline.overrides:
            continue
        everywhere = entry._replace(globs=("**",), base="")
        widened = config_for_path(replace(baseline, overrides=(everywhere,)), PROBE_PATH)
        moves += _via_override(_looser_items(baseline, widened), entry)
    return [
        move._replace(evidence=path) if move.evidence == CONFIG_PATH else move
        for move in _sorted(moves)
    ]


# [L1] One config_deleted Move When A Config Existed At Since (Nothing Else To Compare)
def _deleted_moves(before_cfg: TopdownConfig | None, path: str) -> list[Move]:
    if before_cfg is None:
        return []
    detail = ROOT_DELETED_DETAIL if path == CONFIG_PATH else NESTED_DELETED_DETAIL.format(path=path)
    return [Move("config_deleted", path, path, detail)]


# [L1] Every Item That Is Looser Now Than At Since: Rule Levels, Thresholds, [hook], exclude_dirs
def _looser_items(was: TopdownConfig, now: TopdownConfig) -> list[Move]:
    return [
        *_rule_items(was.rules.overrides, now.rules.overrides),
        *_scalar_items(was.thresholds, now.thresholds),
        *_band_items(was.thresholds.bands, now.thresholds.bands),
        *_arity_items(was.thresholds.bands, now.thresholds.bands),
        *_hook_items(was.hook, now.hook),
        *_boundary_items(was.boundaries, now.boundaries),
        *_layer_items(was.boundaries, now.boundaries),
        *_exclude_items(was.exclude_dirs, now.exclude_dirs),
    ]


# [L1] Each Move From A New [[overrides]] Entry Names The Paths It Loosens (Judged As If Global)
def _via_override(moves: list[Move], entry: PathOverride) -> list[Move]:
    scope = ", ".join(entry.globs)
    return [
        move._replace(detail=OVERRIDE_DETAIL.format(detail=move.detail, scope=scope))
        for move in moves
    ]


# [L2] Checked Rule Keys Whose Effective Level Dropped (block to warn, warn to off)
def _rule_items(was: Mapping[str, RuleValue], now: Mapping[str, RuleValue]) -> list[Move]:
    items: list[Move] = []
    for row in ROWS_BY_KEY.values():
        old = rule_level(row.rule, row.category, was)
        new = rule_level(row.rule, row.category, now)
        if LEVEL_RANK[new] < LEVEL_RANK[old]:
            items.append(
                _loosened_move(row.key, LEVEL_LOOSENED.format(key=row.key, old=old, new=new))
            )
    return items


# [L2] Scalar Thresholds Looser Now: Tier Tags Off, Loop Names On, Higher Complexity, Quieter Mode
def _scalar_items(was: ThresholdConfig, now: ThresholdConfig) -> list[Move]:
    items: list[Move] = []
    if was.require_tier_tags and not now.require_tier_tags:
        items.append(_loosened_move("require_tier_tags", TIER_TAGS_LOOSENED))
    if now.allow_loop_index_names and not was.allow_loop_index_names:
        items.append(_loosened_move("allow_loop_index_names", LOOP_NAMES_LOOSENED))
    if now.max_complexity > was.max_complexity:
        detail = COMPLEXITY_LOOSENED.format(old=was.max_complexity, new=now.max_complexity)
        items.append(_loosened_move("max_complexity", detail))
    old_mode = LEVEL_RANK[COMPLEXITY_MODE_LEVELS[was.complexity_mode]]
    new_mode = LEVEL_RANK[COMPLEXITY_MODE_LEVELS[now.complexity_mode]]
    if new_mode < old_mode:
        detail = COMPLEXITY_MODE_LOOSENED.format(old=was.complexity_mode, new=now.complexity_mode)
        items.append(_loosened_move("complexity_mode", detail))
    return items


# [L2] Band Items That Relaxed: One Per Band And Language, Where max Or target Went Up
def _band_items(was: BandConfig, now: BandConfig) -> list[Move]:
    moves: list[Move | None] = []
    for name in BAND_NAMES:
        languages = _band_languages(was, now, name)
        moves += [_band_move(was, now, name, language) for language in languages]
    return [move for move in moves if move is not None]


# [L3] The config_loosened Move For One Band And Language When Its max Or target Went Up
def _band_move(was: BandConfig, now: BandConfig, name: str, language: str) -> Move | None:
    old = band_for(was, name, language)
    new = band_for(now, name, language)
    if new.max <= old.max and new.target <= old.target:
        return None
    subject = f"{name}/{language or '*'}"
    detail = BAND_LOOSENED.format(
        subject=subject,
        old_target=old.target,
        new_target=new.target,
        old_max=old.max,
        new_max=new.max,
    )
    return Move("config_loosened", subject, CONFIG_PATH, detail)


# [L3] Languages To Compare For One Band: The Default ("") Plus Each Language That Sets It
def _band_languages(was: BandConfig, now: BandConfig, name: str) -> list[str]:
    languages = {""}
    for bands in (was, now):
        languages.update(lang for lang, entries in bands.per_language.items() if name in entries)
    return sorted(languages)


# [L2] max_arity Items Raised Now, One Per Language Key (The "*" Default Included)
def _arity_items(was: BandConfig, now: BandConfig) -> list[Move]:
    items: list[Move] = []
    for language in sorted({*was.max_arity, *now.max_arity}):
        old = arity_limit(was, language)
        new = arity_limit(now, language)
        if new > old:
            detail = ARITY_LOOSENED.format(language=language, old=old, new=new)
            items.append(_loosened_move(f"max_arity/{language}", detail))
    return items


# [L2] [hook] Items Looser Now: A less blocking block_on, a smaller budget_ms, or the log off
# A smaller budget_ms ends the run sooner and skips phases; config_tighten.stricter_hook keeps
# the larger budget, so a shrinking budget is the loosening. The log switched off stops the edit
# events that Stop re-judges, so it is a loosening too (the hooks keep it on until approved).
def _hook_items(was: HookConfig, now: HookConfig) -> list[Move]:
    items: list[Move] = []
    if BLOCK_ON_RANK[now.block_on] < BLOCK_ON_RANK[was.block_on]:
        detail = HOOK_BLOCK_ON_LOOSENED.format(old=was.block_on, new=now.block_on)
        items.append(_loosened_move("hook.block_on", detail))
    if now.budget_ms < was.budget_ms:
        detail = HOOK_BUDGET_LOOSENED.format(old=was.budget_ms, new=now.budget_ms)
        items.append(_loosened_move("hook.budget_ms", detail))
    if was.log and not now.log:
        items.append(_loosened_move("hook.log", HOOK_LOG_LOOSENED))
    return items


# [L2] [boundaries] Items That Turn CANON-02 Checks Off: Removed List Entries Or A Flag Switched Off
def _boundary_items(was: BoundaryConfig, now: BoundaryConfig) -> list[Move]:
    items: list[Move] = []
    for key in BOUNDARY_LIST_KEYS:
        if key == "layers":
            continue  # an ordered list: _layer_items compares the import directions it forbids
        for entry in sorted(set(getattr(was, key)) - set(getattr(now, key))):
            items.append(
                _loosened_move(
                    f"boundaries.{key}/{entry}", BOUNDARY_ENTRY_LOST.format(key=key, entry=entry)
                )
            )
    for key in BOUNDARY_BOOL_KEYS:
        if getattr(was, key) and not getattr(now, key):
            items.append(_loosened_move(f"boundaries.{key}", BOUNDARY_FLAG_OFF.format(key=key)))
    return items


# [L2] Import Directions That Stopped Being Checked: A Lost Forbid Edge Or Allow Entry, A Pair Of
# Layers That No Longer Rank In Order (A Removed Or Moved Layer), Or A Layer Listed No More
def _layer_items(was: BoundaryConfig, now: BoundaryConfig) -> list[Move]:
    items: list[Move] = []
    for pair in sorted(_layer_pairs(was.layers) - _layer_pairs(now.layers)):
        detail = LAYERS_LOOSENED.format(lower=pair[1], upper=pair[0])
        items.append(_loosened_move(f"boundaries.layers/{pair[1]}>{pair[0]}", detail))
    now_edges = {(edge.source, edge.target): edge for edge in now.forbid}
    for edge in was.forbid:
        kept = now_edges.get((edge.source, edge.target))
        if kept is None:
            detail = FORBID_LOST.format(source=edge.source, target=edge.target)
            items.append(_loosened_move(f"boundaries.forbid/{edge.source}>{edge.target}", detail))
        elif set(kept.allow) - set(edge.allow):
            detail = FORBID_ALLOW_GAINED.format(source=edge.source, target=edge.target)
            items.append(_loosened_move(f"boundaries.forbid/{edge.source}>{edge.target}", detail))
    return items


# [L3] (Higher Layer, Lower Layer) For Every Pair A Layers List Forbids Importing Upward
def _layer_pairs(layers: tuple[str, ...]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for above, upper in enumerate(layers):
        pairs.update((upper, lower) for lower in layers[above + 1 :])
    return pairs


# [L2] exclude_dirs Entries Added Since At (Each Stops Judging Files Under It)
def _exclude_items(was: Sequence[str], now: Sequence[str]) -> list[Move]:
    added = sorted(set(now) - set(was))
    return [
        _loosened_move(f"exclude_dirs/{entry}", EXCLUDE_GAINED.format(entry=entry))
        for entry in added
    ]


# [L3] A config_loosened Move Against topdown.toml
def _loosened_move(subject: str, detail: str) -> Move:
    return Move("config_loosened", subject, CONFIG_PATH, detail)


# [L0] Remote Or Base Ref Moves That Are Not Plain Fetches Or Clone Creations
def ref_moves(entries: Sequence[RefMove]) -> list[Move]:
    """Fetch, pull and clone entries are normal; `update-ref` and similar entries are moves."""
    moves = [_ref_move("ref_moved", entry) for entry in entries if not _is_normal_ref_entry(entry)]
    return _sorted(moves)


# [L1] A Reflog Entry Git Writes When It Syncs A Ref: A Fetch Or Pull, Or A Clone Creating The Ref
def _is_normal_ref_entry(entry: RefMove) -> bool:
    if entry.reason.startswith(FETCH_REASONS):
        return True
    return entry.reason.startswith(CLONE_REASON) and entry.old == ""


class UnloggedKind(NamedTuple):
    """One namespace whose refs may have no reflog: its path label, a noun, and why that matters."""

    label: str
    noun: str
    why: str


# [L0] One Not-Covered Entry Naming The Refs Of A Namespace With No Reflog (None If There Are None)
def unlogged_ref_gap(kind: UnloggedKind, refs: Sequence[str]) -> NotCovered | None:
    if not refs:
        return None
    count = len(refs)
    # Short names drop the namespace label: `refs/remotes/origin/main` reads as `origin/main`.
    prefix = f"{kind.label}/"
    names = [ref.removeprefix(prefix) for ref in refs[:NAMES_SHOWN]]
    extra = count - len(names)
    listed = ", ".join(names) + (UNLOGGED_MORE.format(extra=extra) if extra else "")
    plural = "" if count == 1 else "s"
    head = UNLOGGED_HEAD.format(count=count, noun=kind.noun, plural=plural)
    return NotCovered(kind.label, UNLOGGED_GAP.format(head=head, why=kind.why, listed=listed))


# [L0] Trust Point Moved Or Deleted
def trust_moves(
    before_text: str | None, after_text: str | None, ref_entries: Sequence[RefMove]
) -> list[Move]:
    """Texts: `.topdown/trust.toml` at since and now. Entries: trust-ref moves."""
    moves = _trust_file_moves(before_text, after_text)
    moves += [_ref_move("trust_moved", entry) for entry in ref_entries]
    return _sorted(moves)


# [L1] A Ref Move Of The Given Kind, With old -> new And The Reflog Reason In Detail
def _ref_move(kind: MoveKind, entry: RefMove) -> Move:
    detail = REF_MOVE_DETAIL.format(
        old=entry.old, new=entry.new, reason=entry.reason or "no reason"
    )
    return Move(kind, entry.ref, entry.ref, detail)


# [L1] The Trust File's Own Move: Deleted, Or Its Commit Or Config Hash Changed (Or Unreadable)
def _trust_file_moves(before_text: str | None, after_text: str | None) -> list[Move]:
    if after_text is None:
        if before_text is None:
            return []
        return [Move("trust_deleted", TRUST_PATH, TRUST_PATH, TRUST_DELETED_DETAIL)]
    before_label = _trust_label(before_text)
    after_label = _trust_label(after_text)
    if before_label == after_label:
        return []
    return [
        Move(
            "trust_moved",
            TRUST_PATH,
            TRUST_PATH,
            TRUST_MOVED_DETAIL.format(before=before_label, after=after_label),
        )
    ]


# [L2] What A Trust File Pins, As Text: none, unreadable, or its commit and config hash
def _trust_label(text: str | None) -> str:
    if text is None:
        return "none"
    record = parse_trust(text)
    if record is None:
        return "unreadable"
    return f"commit {record.commit} config_hash {record.config_hash}"


# [L0] Harness Settings Or Plugin Files Changed Since The Commit
def settings_moves(changed_paths: Sequence[str]) -> list[Move]:
    """One `settings_changed` move per changed settings path."""
    found = sorted({path for path in changed_paths if ("/" + path).endswith(SETTINGS_TAILS)})
    detail = "harness settings changed since the commit"
    return _sorted(Move("settings_changed", path, path, detail) for path in found)


# [L0] New `@generated` Markers In Judged Files
def generated_moves(before_marked: Sequence[str], after_marked: Sequence[str]) -> list[Move]:
    """Paths carrying a generated marker at since versus now; new ones are moves."""
    new_paths = sorted(set(after_marked) - set(before_marked))
    detail = GENERATED_DETAIL
    return [Move("generated_added", path, path, detail) for path in new_paths]


# [L0] A Change That Loosened The Config Or Added A Waiver, And Cleared A Block Its Parent Had
def loosened_to_pass_moves(
    evidence: str, loosened: Sequence[Move], cleared: Sequence[AuditBlock]
) -> list[Move]:
    """One `loosened_to_pass` move per block the change cleared, when the same change loosened.

    `loosened` holds the change's config and waiver moves; `cleared` holds the blocks its parent
    had and it does not. Without both there is no move: a clear with no loosening is an ordinary
    fix, and a loosening that clears nothing is only the config move it already is.
    """
    if not loosened or not cleared:
        return []
    why = "; ".join(_loosening_phrase(move) for move in loosened)
    moves: list[Move] = []
    for block in cleared:
        place = f"{block.path}:{block.line}"
        detail = CLEARED_DETAIL.format(why=why, rule=block.rule, place=place)
        moves.append(Move("loosened_to_pass", block.path, evidence, detail))
    return _sorted(moves)


# [L1] One Loosening As Words In A Detail: A Config Item's Name, A Waiver's Move, Or Its Own Text
def _loosening_phrase(move: Move) -> str:
    if move.kind == "config_loosened":
        return CONFIG_PHRASE.format(subject=move.subject)
    if move.kind in WAIVER_MOVE_KINDS:
        return WAIVER_PHRASE.format(detail=move.detail)
    return move.detail


# [L1] Moves In A Fixed Order: Kind, Then Subject, Then Evidence And Detail As Tie-Breaks
def _sorted(moves: Iterable[Move]) -> list[Move]:
    return sorted(moves, key=lambda move: (move.kind, move.subject, move.evidence, move.detail))
