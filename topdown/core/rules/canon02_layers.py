"""CANON-02/layer-import: import direction between folders the project wrote in topdown.toml.

Opt-in and cross-file: nothing is inferred, so with neither `layers` nor `[[boundaries.forbid]]`
declared the rule does no work. Imports come from the same resolvers as the refactor-plan graph;
an import that does not resolve to a scanned file is skipped, never guessed.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator

from topdown.core.config import BoundaryConfig, TopdownConfig
from topdown.core.config_forbid import ForbidEdge
from topdown.core.config_overrides import config_for_path
from topdown.core.graph.import_resolvers import ResolverContext, resolver_for
from topdown.core.ir.unit_symbols import attach_symbols
from topdown.core.models import ParsedBlock, ParsedFile, Violation
from topdown.core.rule_levels import apply_levels
from topdown.core.rules.layer_entry import entry_covers
from topdown.core.rules.llm08_crossfile import CrossFileOutcome
from topdown.core.rules.suppress import filter_suppressed_with_hits

RULE = "CANON-02"
CATEGORY = "layer-import"
LAYER_MESSAGE = (
    "'{source_dir}' (layer '{source_layer}') imports '{target_dir}' (layer '{target_layer}'), "
    "but layers = {layers} lets a layer import only layers listed after it "
    "-> invert the dependency or move the shared code into a lower layer."
)
FORBID_MESSAGE = (
    "'{source_dir}' imports '{target_dir}', which [[boundaries.forbid]] from = '{source}' "
    "to = '{target}' forbids -> invert the dependency or route it through an allowed module."
)


# [L0] Layer-Import Findings For Every Scanned File (Empty, And No Work Done, When Not Configured)
def layer_import_outcome(
    parsed_files: tuple[ParsedFile, ...], config: TopdownConfig, context: ResolverContext
) -> CrossFileOutcome:
    boundaries = config.boundaries
    if not (boundaries.layers or boundaries.forbid):
        return CrossFileOutcome((), frozenset())
    found: list[Violation] = []
    consumed: set[tuple[str, int]] = set()
    for parsed in parsed_files:
        path = parsed.rel_posix_path
        overrides = config_for_path(config, path).rules.overrides
        kept: list[Violation] = []
        for block in parsed.blocks:
            raw = _block_findings(path, block, boundaries, context)
            block_kept, used = filter_suppressed_with_hits(apply_levels(raw, overrides), block)
            kept.extend(block_kept)
            consumed.update((path, line) for line in used)
        found.extend(attach_symbols(kept, parsed, config))
    ordered = sorted(found, key=lambda entry: (entry.path, entry.line))
    return CrossFileOutcome(tuple(ordered), frozenset(consumed))


# [L1] Violations Of One Block: Each Import That Resolves To A File Under A Written Rule
def _block_findings(
    path: str, block: ParsedBlock, boundaries: BoundaryConfig, context: ResolverContext
) -> list[Violation]:
    found: dict[tuple[int, str], Violation] = {}
    for line, target in _resolved_imports(path, block, context):
        message = _ban_message(path, target, boundaries)
        if message is not None:
            found.setdefault((line, message), Violation(path, line, RULE, message, CATEGORY))
    return list(found.values())


# [L2] (Line, Imported File) For Every Import Of The Block That Resolves To Another Scanned File
def _resolved_imports(
    path: str, block: ParsedBlock, context: ResolverContext
) -> Iterator[tuple[int, str]]:
    resolver = resolver_for(block.spec.name)
    if resolver is None:
        return
    for line, token in block.imports:
        yield from (
            (line, found) for found in sorted(resolver(token, path, context)) if found != path
        )


# [L2] Why An Import Of `target` From `path` Is Forbidden By The Written Rules, Or None
def _ban_message(path: str, target: str, boundaries: BoundaryConfig) -> str | None:
    source_dir, target_dir = posixpath.dirname(path) or ".", posixpath.dirname(target) or "."
    source_rank = _layer_rank(path, boundaries.layers)
    target_rank = _layer_rank(target, boundaries.layers)
    if source_rank is not None and target_rank is not None and target_rank < source_rank:
        return LAYER_MESSAGE.format(
            source_dir=source_dir,
            source_layer=boundaries.layers[source_rank],
            target_dir=target_dir,
            target_layer=boundaries.layers[target_rank],
            layers=list(boundaries.layers),
        )
    for edge in boundaries.forbid:
        if _edge_forbids(edge, path, target):
            return FORBID_MESSAGE.format(
                source_dir=source_dir,
                target_dir=target_dir,
                source=edge.source,
                target=edge.target,
            )
    return None


# [L3] Position Of The First Layer Folder A File Sits Under, Or None When It Is In No Layer
def _layer_rank(path: str, layers: tuple[str, ...]) -> int | None:
    ranks = [rank for rank, layer in enumerate(layers) if entry_covers(layer, path)]
    return ranks[0] if ranks else None


# [L3] Whether A [[boundaries.forbid]] Edge Bans This Import (The Target Is Not Allow-Listed)
def _edge_forbids(edge: ForbidEdge, path: str, target: str) -> bool:
    if not (entry_covers(edge.source, path) and entry_covers(edge.target, target)):
        return False
    return not any(entry_covers(allowed, target) for allowed in edge.allow)
