"""R6 waiver gate: a topdown-ignore absent at the base ref is pending and does not suppress."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from dataclasses import replace

from topdown.core.ir.comments import IGNORE_PATTERN
from topdown.core.models import ParsedBlock, ParsedFile


# [L0] Directive Lines Not Present At The Base Ref (Every Directive When There Is No Base)
def pending_waiver_lines(parsed: ParsedFile, base_text: str | None) -> tuple[int, ...]:
    lines: set[int] = set()
    for block in parsed.blocks:
        lines.update(block.directives)
    if base_text is None:
        return tuple(sorted(lines))
    remaining = _base_key_counts(base_text)
    current = parsed.raw_source.splitlines()
    pending: list[int] = []
    for line in sorted(lines):
        key = waiver_key(current[line - 1])
        if key is not None and remaining[key] > 0:
            remaining[key] -= 1
        else:
            pending.append(line)
    return tuple(pending)


# [L0] The Parsed File With The Given Directive Lines Removed From Every Block
def without_waivers(parsed: ParsedFile, lines: Collection[int]) -> ParsedFile:
    blocks: list[ParsedBlock] = []
    for block in parsed.blocks:
        kept = {line: entry for line, entry in block.directives.items() if line not in lines}
        blocks.append(replace(block, directives=kept))
    return replace(parsed, blocks=tuple(blocks))


# [L2] Multiset Of Waiver Keys Over Every Line Of The Base Text
def _base_key_counts(base_text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for line in base_text.splitlines():
        key = waiver_key(line)
        if key is not None:
            counts[key] += 1
    return counts


# [L3] Identity Of A Waiver Line: Its Argument Text With Whitespace Removed, None Without One
def waiver_key(line_text: str) -> str | None:
    match = IGNORE_PATTERN.search(line_text)
    if match is None:
        return None
    return "topdown-ignore(" + "".join((match.group(1) or "").split()) + ")"
