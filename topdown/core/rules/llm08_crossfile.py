"""LLM-08/duplicate-function: a function whose alpha-renamed shape repeats one in another file."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.config_overrides import config_for_path
from topdown.core.ir.unit_symbols import attach_symbols
from topdown.core.models import FunctionEntry, ParsedBlock, ParsedFile, Violation
from topdown.core.rule_levels import apply_levels
from topdown.core.rules.llm08_dedup import function_skeleton_hash
from topdown.core.rules.suppress import filter_suppressed_with_hits

RULE = "LLM-08"
CATEGORY = "duplicate-function"
DUPLICATE_FUNCTION_MESSAGE = (
    "identical in shape to {path}:{name} (L{line}); call it or move both to one module."
)


class Member(NamedTuple):
    """One hashed function: where it lives and the block that holds its waivers."""

    path: str
    line: int
    name: str
    block: ParsedBlock


@dataclass(frozen=True)
class CrossFileOutcome:
    """Duplicate-function findings plus the (path, line) waiver directives they consumed."""

    violations: tuple[Violation, ...]
    consumed_waivers: frozenset[tuple[str, int]]


# [L0] Findings For Every Function Shape Shared By Two Or More Files (Check Only, Never The Hook)
def duplicate_function_findings(
    parsed_files: Sequence[ParsedFile], config: TopdownConfig
) -> tuple[Violation, ...]:
    return duplicate_function_outcome(parsed_files, config).violations


# [L1] Findings Plus Consumed Waivers; Each File Is Judged Under Its Own Effective Config
def duplicate_function_outcome(
    parsed_files: Sequence[ParsedFile], config: TopdownConfig
) -> CrossFileOutcome:
    by_path = {parsed.rel_posix_path: parsed for parsed in parsed_files}
    pending: dict[int, tuple[ParsedBlock, list[Violation]]] = {}
    for members in _groups_by_hash(parsed_files).values():
        if len({member.path for member in members}) < 2:
            continue
        ordered = sorted(members, key=lambda member: (member.path, member.line))
        for member in ordered[1:]:
            first = ordered[0]
            message = DUPLICATE_FUNCTION_MESSAGE.format(
                path=first.path, name=first.name, line=first.line
            )
            pending.setdefault(id(member.block), (member.block, []))[1].append(
                Violation(member.path, member.line, RULE, message, category=CATEGORY)
            )
    return _judged(pending, by_path, config)


# [L2] Hashed Functions And Methods Of Every File, Grouped By Shape
def _groups_by_hash(parsed_files: Sequence[ParsedFile]) -> dict[str, list[Member]]:
    groups: dict[str, list[Member]] = {}
    for path, block in _path_blocks(parsed_files):
        for digest, entry in hashed_entries(block):
            groups.setdefault(digest, []).append(Member(path, entry.start_line, entry.name, block))
    return groups


# [L2] Each Block's Violations After Level, Rule Toggle And Waivers; Symbols Once Per File
def _judged(
    pending: dict[int, tuple[ParsedBlock, list[Violation]]],
    by_path: dict[str, ParsedFile],
    config: TopdownConfig,
) -> CrossFileOutcome:
    kept_by_path: dict[str, list[Violation]] = {}
    consumed: set[tuple[str, int]] = set()
    for block, violations in pending.values():
        path = violations[0].path
        file_config = config_for_path(config, path)
        leveled = apply_levels(violations, file_config.rules.overrides)
        kept, used = filter_suppressed_with_hits(leveled, block)
        kept_by_path.setdefault(path, []).extend(kept)
        consumed.update((path, line) for line in used)
    found: list[Violation] = []
    for path, kept in kept_by_path.items():
        found.extend(attach_symbols(kept, by_path[path], config))
    return CrossFileOutcome(tuple(sorted(found, key=_sort_key)), frozenset(consumed))


# [L3] Every (Path, Block) Pair Of The Parsed Files
def _path_blocks(parsed_files: Sequence[ParsedFile]) -> Iterator[tuple[str, ParsedBlock]]:
    for parsed in parsed_files:
        for block in parsed.blocks:
            yield parsed.rel_posix_path, block


# [L3] (Digest, Entry) For Each Top-Level Function And Type Member Above The Statement Floor
def hashed_entries(block: ParsedBlock) -> list[tuple[str, FunctionEntry]]:
    hashed: list[tuple[str, FunctionEntry]] = []
    for entry in (*block.top_functions, *block.member_functions):
        if block.declared_tags.get((entry.name, entry.start_line)) == 0:
            continue
        digest = function_skeleton_hash(block, entry)
        if digest is not None:
            hashed.append((digest, entry))
    return hashed


# [L3] Report Order: Path, Line
def _sort_key(entry: Violation) -> tuple[str, int]:
    return entry.path, entry.line
