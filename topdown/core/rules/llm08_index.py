"""Skeleton rows: per-file duplicate fingerprints, so partners need no parse of every file."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from topdown.core.models import ParsedFile
from topdown.core.rules.llm08_crossfile import hashed_entries


class SkeletonRow(NamedTuple):
    """One hashed function: its shape digest, line and name."""

    digest: str
    line: int
    name: str


# [L1] Every Hashed Function Of A File As A Row, In Block Order
def skeleton_rows(parsed: ParsedFile) -> tuple[SkeletonRow, ...]:
    rows: list[SkeletonRow] = []
    for block in parsed.blocks:
        for digest, entry in hashed_entries(block):
            rows.append(SkeletonRow(digest, entry.start_line, entry.name))
    return tuple(rows)


# [L1] Paths In Others Holding Any Digest That Also Occurs In Changed
def partner_paths(
    changed: Mapping[str, Sequence[SkeletonRow]], others: Mapping[str, Sequence[SkeletonRow]]
) -> frozenset[str]:
    wanted: set[str] = set()
    for rows in changed.values():
        wanted.update(row.digest for row in rows)
    found: set[str] = set()
    for path, rows in others.items():
        if any(row.digest in wanted for row in rows):
            found.add(path)
    return frozenset(found)
