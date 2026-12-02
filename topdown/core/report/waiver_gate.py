"""R6 waiver gate: a topdown-ignore absent at the base ref is pending and does not suppress."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from dataclasses import replace
from typing import NamedTuple

from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.comments import IGNORE_PATTERN
from topdown.core.ir.headers import entry_anchor_headers
from topdown.core.models import ParsedBlock, ParsedFile
from topdown.core.report.outline import owned_members
from topdown.core.rules.canon01_types import type_declaration_spans


class SymbolSpan(NamedTuple):
    """A declaration's lines (outer start to end), its header lines, and the symbol it names."""

    start: int
    end: int
    header_lines: frozenset[int]
    symbol: str


# [L0] Directive Lines Not Present At The Base Ref (Every Directive When There Is No Base);
# A Base Waiver Approves One Current Waiver Only On The Same Key And The Same Symbol
def pending_waiver_lines(
    parsed: ParsedFile, base_text: str | None, *, base_parsed: ParsedFile | None = None
) -> tuple[int, ...]:
    current = waiver_symbols(parsed)
    if base_text is None:
        return tuple(sorted(current))
    if base_parsed is None:
        base_parsed = build_parsed_file(base_text, parsed.rel_posix_path, parsed.abs_path_str)
    remaining = _base_key_counts(base_parsed)
    current_lines = parsed.raw_source.split("\n")
    pending: list[int] = []
    for line, symbol in sorted(current.items()):
        key = waiver_key(current_lines[line - 1])
        if key is not None and remaining[(key, symbol)] > 0:
            remaining[(key, symbol)] -= 1
        else:
            pending.append(line)
    return tuple(pending)


# [L0] The Pending Lines Whose Waiver Key Sits At The Base On Another Symbol (Moved Or Renamed)
def moved_waiver_lines(
    parsed: ParsedFile, pending: Collection[int], base_parsed: ParsedFile | None
) -> tuple[int, ...]:
    if base_parsed is None:
        return ()
    base_keys = {key for key, _ in _base_key_counts(base_parsed)}
    current_lines = parsed.raw_source.split("\n")
    return tuple(line for line in pending if waiver_key(current_lines[line - 1]) in base_keys)


# [L0] The Parsed File With The Given Directive Lines Removed From Every Block
def without_waivers(parsed: ParsedFile, lines: Collection[int]) -> ParsedFile:
    blocks: list[ParsedBlock] = []
    for block in parsed.blocks:
        kept = {line: entry for line, entry in block.directives.items() if line not in lines}
        blocks.append(replace(block, directives=kept))
    return replace(parsed, blocks=tuple(blocks))


# [L1] Multiset Of (Waiver Key, Symbol) Over Every Directive Of The Parsed Base
def _base_key_counts(base: ParsedFile) -> Counter[tuple[str, str]]:
    counts: Counter[tuple[str, str]] = Counter()
    base_lines = base.raw_source.split("\n")
    for line, symbol in waiver_symbols(base).items():
        key = waiver_key(base_lines[line - 1])
        if key is not None:
            counts[(key, symbol)] += 1
    return counts


# [L2] Waiver Line To The Symbol It Sits On, Over Every Block Of The File
def waiver_symbols(parsed: ParsedFile) -> dict[int, str]:
    symbols: dict[int, str] = {}
    for block in parsed.blocks:
        if not block.directives:
            continue
        spans = _symbol_spans(block)
        for line in block.directives:
            symbols[line] = _symbol_at(line, spans)
    return symbols


# [L3] Declaration Spans As (Outer Start, End, Header Lines, Symbol): Functions By Name, Types By
# Their Declaration Line Text; The Same Anchors The Suppression Logic Uses
def _symbol_spans(block: ParsedBlock) -> list[SymbolSpan]:
    functions = block.top_functions + block.member_functions
    owned = {id(entry): f"{owner}.{entry.name}" for owner, entry in owned_members(block)}
    types = type_declaration_spans(block)
    headers = entry_anchor_headers(
        functions,
        types,
        raw_lines=block.raw_lines,
        comment_lines=block.comment_lines,
        lang_name=block.spec.name,
    )
    spans = [
        SymbolSpan(
            anchors[0].outer_start_line,
            anchors[0].end_line,
            lines,
            owned.get(id(entry), entry.name),
        )
        for entry, (lines, anchors) in zip(functions, headers, strict=True)
    ]
    for span in types:
        label = "type " + block.raw_lines[span.start_line - 1].strip()
        header = frozenset(range(span.outer_start_line, span.start_line + 1))
        spans.append(SymbolSpan(span.outer_start_line, span.start_line, header, label))
    return spans


# [L3] Symbol Of The Innermost Span A Waiver Line Sits In Or Directly Above; Empty At Module Level
def _symbol_at(line: int, spans: list[SymbolSpan]) -> str:
    hits = [span for span in spans if span.start <= line <= span.end or line in span.header_lines]
    if not hits:
        return ""
    return max(hits, key=lambda span: span.start).symbol


# [L3] Identity Of A Waiver Line: Its Argument Text With Whitespace Removed, None Without One
def waiver_key(line_text: str) -> str | None:
    match = IGNORE_PATTERN.search(line_text)
    if match is None:
        return None
    return "topdown-ignore(" + "".join((match.group(1) or "").split()) + ")"
