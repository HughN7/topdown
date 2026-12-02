"""CANON-01 tier-signpost math: longest call paths, valid tier bounds, and tag violations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.models import (
    CallGraph,
    DeclaredTags,
    FnKey,
    FnPair,
    FunctionEntry,
    ParsedBlock,
    Violation,
)
from topdown.core.rules.canon01_chains import (
    chain_depths,
    compute_all_pairs_longest_paths,
    full_chain,
)
from topdown.core.rules.canon01_effect_layer import (
    EffectLayer,
    depth_below_effect_layer,
    effect_layer_of,
    is_effect_shadowed,
)
from topdown.core.rules.canon01_lookalike import LOOKALIKE_FOLD
from topdown.core.rules.canon01_member_graph import member_tier_graphs
from topdown.core.testing_scope import is_test_path

TIER_TAGS_OFF_HINT = "require_tier_tags = false in topdown.toml"
RANGE_MESSAGE = (
    "'{name}' is tagged [L{tag}] outside valid tier range ({valid}) "
    "for depth {depth} and height {height} -> update tier tag."
)
CEILING_MESSAGE = (
    "'{name}' is tagged [L{tag}] in a call chain exceeding L0->L3 ceiling "
    "(depth {depth}, height {height}) -> flatten call depth."
)
MISSING_DEEP_MESSAGE = (
    "'{name}' is missing a tier signpost comment in a call chain exceeding L0..L3 depth "
    "(valid: none) -> flatten the call chain to fit within L0..L3 depth and add a tier "
    "signpost."
)
MISSING_MULTI_MESSAGE = (
    "'{name}' is missing a tier signpost comment in a multi-tier module -> "
    "add '{prefix} [{first}]' (valid: {label}) above the function "
    "or set " + TIER_TAGS_OFF_HINT + "."
)
_ALL_TIERS = ("L0", "L1", "L2", "L3")  # what "no tier is ruled out" looks like


class TierBounds(NamedTuple):
    """Call-depth bounds and the tiers a function may legally declare."""

    d_max: int
    height: int
    lb_0: int
    ub_0: int
    is_adapter: bool
    valid_tiers: list[str]
    unknown: bool = False  # the call paths here were too tangled to measure; bounds are not claims


class TierContext(NamedTuple):
    """Everything the per-function tag check needs, computed once per block."""

    file_path: str
    call_graph: CallGraph
    declared_tags: DeclaredTags
    dist_map: dict[FnPair, int]
    bounds_map: dict[FnKey, TierBounds]
    comment_prefix: str
    effect_layer: EffectLayer
    lookalikes: Mapping[FnKey, str] = MappingProxyType({})  # key -> the lookalike comment text


# [L0] Tier-Tag Violations (Missing, Out Of Range, Or Too Close To A Tagged Ancestor)
def check_tier_tags(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    found = _graph_tier_violations(block, config, block.top_functions, block.call_graph)
    for graph in member_tier_graphs(block):
        found.extend(
            _graph_tier_violations(
                block, config, graph.members, graph.call_graph, waived=graph.tag_exempt
            )
        )
    return found


# [L1] Tier-Tag Violations Within One Call Graph (Free Functions Or One Type's Members)
def _graph_tier_violations(
    block: ParsedBlock,
    config: TopdownConfig,
    functions: Sequence[FunctionEntry],
    call_graph: CallGraph,
    *,
    waived: frozenset[FnKey] = frozenset(),
) -> list[Violation]:
    keys: list[FnKey] = [(entry.name, entry.start_line) for entry in functions]
    dist_map = compute_all_pairs_longest_paths(keys, call_graph)
    bounds_map = compute_tier_bounds(keys, dist_map, declared_tags=block.declared_tags)
    prefix = "#" if block.spec.name == "python" else "//"
    layer = effect_layer_of(keys, dist_map, block.declared_tags)
    ctx = TierContext(
        block.file_path, call_graph, block.declared_tags, dist_map, bounds_map, prefix, layer
    )
    ctx = ctx._replace(lookalikes={tag.key: tag.text for tag in block.lookalike_tags})
    needs_tags = (
        config.thresholds.require_tier_tags
        and not is_test_path(block.file_path, config)
        and len(functions) >= 2
        and any(call_graph.values())
    )
    found = (
        _entry_violation(entry, ctx, needs_tags, skip_keys=block.multi_tag_keys | waived)
        for entry in functions
    )
    return [violation for violation in found if violation is not None]


# [L2] One Function's Tier-Tag Verdict
def _entry_violation(
    entry: FunctionEntry, ctx: TierContext, needs_tags: bool, *, skip_keys: frozenset[FnKey]
) -> Violation | None:
    key: FnKey = (entry.name, entry.start_line)
    tag = ctx.declared_tags.get(key)
    bounds = ctx.bounds_map[key]
    if bounds.unknown:
        return _unknown_bounds_violation(entry, ctx, needs_tags=needs_tags, skip_keys=skip_keys)
    message: str | None = None
    if tag is None:
        if needs_tags and key not in skip_keys:
            message = missing_tier_message(
                entry.name, bounds.valid_tiers, ctx.comment_prefix, ctx.lookalikes.get(key, "")
            )
    elif tag == 3 and bounds.height > 0:
        message = (
            f"'{entry.name}' is tagged [L3] (leaf) but calls local functions "
            "-> update tag or move local calls to L1/L2."
        )
    elif tag < bounds.lb_0 or tag > bounds.ub_0:
        message = _range_message(entry.name, tag, bounds)
    else:
        ancestor = _shallow_ancestor(key, tag, bounds.is_adapter, ctx=ctx)
        message = None if ancestor is None else _ancestor_message(entry.name, tag, ancestor)
    if message is None:
        return None
    return Violation(ctx.file_path, entry.start_line, "CANON-01", message, "tier-tag")


# [L3] What Is Certain About A Function Whose Call Depth Could Not Be Measured (Nothing Else)
def _unknown_bounds_violation(
    entry: FunctionEntry, ctx: TierContext, *, needs_tags: bool, skip_keys: frozenset[FnKey]
) -> Violation | None:
    # Why: lengths found are real paths, so only "missing" and "[L3] but calls local code" hold;
    # a tier range or an ancestor distance could be off, so those are neither blocked nor passed.
    key: FnKey = (entry.name, entry.start_line)
    tag = ctx.declared_tags.get(key)
    message: str | None = None
    if tag is None and needs_tags and key not in skip_keys:
        message = (
            f"'{entry.name}' is missing a tier signpost comment and its call chains are too "
            "tangled to measure within the step budget (valid tiers unknown) -> flatten the "
            "call chains, then add the tier signpost."
        )
    elif tag == 3 and ctx.bounds_map[key].height > 0:
        message = (
            f"'{entry.name}' is tagged [L3] (leaf) but calls local functions "
            "-> update tag or move local calls to L1/L2."
        )
    if message is None:
        return None
    return Violation(ctx.file_path, entry.start_line, "CANON-01", message, "tier-tag")


# [L2] Valid Tier Ranges For Every Function Given Declared Tags Elsewhere
def compute_tier_bounds(
    fn_keys: list[FnKey], dist: dict[FnPair, int], *, declared_tags: DeclaredTags
) -> dict[FnKey, TierBounds]:
    d_max: dict[FnKey, int] = {}
    height: dict[FnKey, int] = {}
    for key in fn_keys:
        d_max[key] = max((distance for (_, dst), distance in dist.items() if dst == key), default=0)
        height[key] = max(
            (distance for (src, _), distance in dist.items() if src == key), default=0
        )
    layer = effect_layer_of(fn_keys, dist, declared_tags)
    adapters: set[FnKey] = set()
    for key in fn_keys:
        if height[key] != 0 or d_max[key] != 1:
            continue
        if all(
            d_max[caller] == 0 and declared_tags.get(caller) in {0, None}
            for (caller, dst), distance in dist.items()
            if dst == key and distance == 1
        ):
            adapters.add(key)
    unmeasured = getattr(dist, "unknown", frozenset())
    bounds: dict[FnKey, TierBounds] = {}
    for key in fn_keys:
        if key in unmeasured:  # Why: a tier range from partial paths would be a false claim
            bounds[key] = TierBounds(
                d_max[key], height[key], 0, 3, False, list(_ALL_TIERS), unknown=True
            )
            continue
        is_adapter = key in adapters
        lb_0 = 0 if is_adapter or key in layer.chain else depth_below_effect_layer(key, layer)
        ub_0 = 3 - height[key]
        lower = _ancestor_lower_bounds(key, dist, declared_tags, is_adapter=is_adapter, layer=layer)
        upper = _descendant_upper_bounds(key, dist, declared_tags, adapters=adapters, layer=layer)
        lb, ub = max([lb_0, *lower]), min([ub_0, *upper])
        valid = [f"L{tier}" for tier in range(4) if lb <= tier <= ub]
        bounds[key] = TierBounds(d_max[key], height[key], lb_0, ub_0, is_adapter, valid)
    return bounds


# [L3] Message For A Tag Outside The Valid Tier Range
def _range_message(name: str, tag: int, bounds: TierBounds) -> str:
    valid = [f"[L{tier}]" for tier in range(4) if bounds.lb_0 <= tier <= bounds.ub_0]
    if valid:
        return RANGE_MESSAGE.format(
            name=name, tag=tag, valid=", ".join(valid), depth=bounds.d_max, height=bounds.height
        )
    return CEILING_MESSAGE.format(name=name, tag=tag, depth=bounds.d_max, height=bounds.height)


# [L3] First Tagged Ancestor As (key, tag, distance) That Sits Too Close To A Tag
def _shallow_ancestor(
    key: FnKey, tag: int, is_adapter: bool, *, ctx: TierContext
) -> tuple[FnKey, int, int] | None:
    for anc_key, anc_tag in ctx.declared_tags.items():
        dist = ctx.dist_map.get((anc_key, key))
        if anc_key == key or anc_tag is None or dist is None:
            continue
        if is_effect_shadowed(anc_key, key, ctx.effect_layer):
            continue
        if tag - anc_tag < dist and not (is_adapter and (dist, anc_tag, tag) == (1, 0, 0)):
            return anc_key, anc_tag, dist
    return None


# [L3] Message For A Tag Too Shallow Relative To A Tagged Ancestor
def _ancestor_message(name: str, tag: int, ancestor: tuple[FnKey, int, int]) -> str:
    anc_key, anc_tag, dist = ancestor
    required = anc_tag + dist
    head = f"'{name}' is tagged [L{tag}] at call distance {dist} below '{anc_key[0]}'"
    if required <= 3:
        return f"{head} ([L{anc_tag}]) -> callee tier must be at least [L{required}]."
    return (
        f"{head} ([L{anc_tag}]), which exceeds L0->L3 depth "
        f"-> update '{anc_key[0]}' tier tag or flatten call depth."
    )


# [L3] Missing Tier Signpost Message
def missing_tier_message(
    name: str, valid_tiers: list[str], comment_prefix: str, lookalike: str = ""
) -> str:
    fold = LOOKALIKE_FOLD.format(text=lookalike) if lookalike else ""  # Why: name the valid tags
    if not valid_tiers:
        return MISSING_DEEP_MESSAGE.format(name=name) + fold
    first, last = valid_tiers[0], valid_tiers[-1]
    label = f"[{first}]" if len(valid_tiers) == 1 else f"[{first}]..[{last}]"
    multi = MISSING_MULTI_MESSAGE.format(name=name, prefix=comment_prefix, first=first, label=label)
    return multi + fold


# [L3] Deepest Local Call Chain From One Function (And Whether Its End Calls Locally)
def compute_chain_depth(start_key: FnKey, call_graph: CallGraph) -> tuple[int, bool]:
    found = chain_depths([start_key], call_graph)[start_key]
    return found.depth, found.leaf_calls_local


# [L3] Longest Simple Call Path From One Function (Callees In Sorted Order; Strictly Longer Wins)
def deepest_chain(start_key: FnKey, call_graph: CallGraph) -> tuple[FnKey, ...]:
    return full_chain(start_key, chain_depths([start_key], call_graph))


# [L3] Minimum Tier Implied By Tagged Ancestors
def _ancestor_lower_bounds(
    key: FnKey,
    dist: dict[FnPair, int],
    declared: DeclaredTags,
    *,
    is_adapter: bool,
    layer: EffectLayer,
) -> list[int]:
    return [
        (declared[anc] or 0) + distance
        for (anc, dst), distance in dist.items()
        if dst == key
        and declared.get(anc) is not None
        and not (distance == 1 and declared[anc] == 0 and is_adapter)
        and not is_effect_shadowed(anc, key, layer)
    ]


# [L3] Maximum Tier Implied By Tagged Descendants
def _descendant_upper_bounds(
    key: FnKey,
    dist: dict[FnPair, int],
    declared: DeclaredTags,
    *,
    adapters: set[FnKey],
    layer: EffectLayer,
) -> list[int]:
    return [
        0
        if (distance == 1 and declared[desc] == 0 and desc in adapters)
        else (declared[desc] or 0) - distance
        for (src, desc), distance in dist.items()
        if src == key
        and declared.get(desc) is not None
        and (desc in adapters or not is_effect_shadowed(key, desc, layer))
    ]
