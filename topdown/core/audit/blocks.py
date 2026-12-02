"""Pure diff of block-level findings: what is new since the commit, and what was already there."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from topdown.core.audit.models import AuditBlock
from topdown.core.models import Violation

BlockKey = tuple[str, str, str]


# [L0] Block-Level Findings Now That Were Not There At Since, And A Count Of The Ones That Were
def new_blocks(
    now: Sequence[Violation], then: Sequence[Violation]
) -> tuple[tuple[AuditBlock, ...], int]:
    """Match by (path, rule, symbol), each earlier block cancelling at most one current block."""
    remaining = Counter(_block_key(entry) for entry in then if entry.level == "block")
    fresh: list[AuditBlock] = []
    preexisting = 0
    for entry in now:
        if entry.level != "block":
            continue
        key = _block_key(entry)
        if remaining[key] > 0:
            remaining[key] -= 1
            preexisting += 1
            continue
        fresh.append(AuditBlock(entry.path, entry.line, entry.rule, entry.symbol, entry.message))
    return tuple(fresh), preexisting


# [L2] How Many Block-Level Findings Each Path Holds
def block_counts(entries: Sequence[Violation]) -> dict[str, int]:
    return dict(Counter(entry.path for entry in entries if entry.level == "block"))


# [L3] Identity Of A Block For The Before/After Match: Path, Rule And Enclosing Symbol
def _block_key(entry: Violation) -> BlockKey:
    return (entry.path, entry.rule, entry.symbol)
