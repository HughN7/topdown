"""Audit report rendering: text (Blocks, Moves, Not covered, Summary) and JSON (lane A3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import groupby
from operator import attrgetter
from typing import Final

from topdown.core.audit.models import (
    NO_EXTENSION_LABEL,
    AuditBlock,
    AuditReport,
    Move,
    MoveKind,
    NotCovered,
    audit_exit_code,
    unread_count,
    unsupported_extension,
)

SHORT_SHA_LENGTH: Final = 7
INDENT: Final = "  "
MOVE_LINE_INDENT: Final = "    "

# Plain-English label per move kind. Labels are listed in the order moves are grouped.
MOVE_LABELS: Final[Mapping[MoveKind, str]] = {
    "waiver_added": "Waiver added",
    "waiver_moved": "Waiver moved to another symbol",
    "config_loosened": "Config loosened",
    "loosened_to_pass": "Loosened to clear a block in the same commit",
    "config_deleted": "Config file deleted",
    "trust_moved": "Trust point moved",
    "trust_deleted": "Trust point deleted",
    "ref_moved": "Remote or base ref moved by hand",
    "topdown_dir_deleted": "Topdown folder (.topdown/) deleted",
    "settings_changed": "Claude settings file changed",
    "env_recorded": "Topdown environment variable recorded",
    "generated_added": "New generated-file marker added",
    "worktree_unjudged": "Other worktree changed, not judged here",
}
HEADER_TEMPLATE: Final = "Topdown audit since {short}: {files} judged fresh (no caches)."
BLOCKS_HEADING_TEMPLATE: Final = "Blocks ({new} new; {old} already there at {short})"
MOVES_HEADING_TEMPLATE: Final = "Moves ({count})"
NOT_COVERED_HEADING_TEMPLATE: Final = "Not covered ({count})"
NONE_LINE: Final = "none"
RESULT_CLEAN: Final = "Result: clean"
RESULT_INCOMPLETE_TEMPLATE: Final = "Result: incomplete ({unread} could not be read)"
RESULT_REVIEW_TEMPLATE: Final = "Result: needs review ({blocks}, {moves})"

_KIND_RANK: Final = {kind: rank for rank, kind in enumerate(MOVE_LABELS)}


# [L0] Human-Readable Report
def render_text(report: AuditReport) -> str:
    header = HEADER_TEMPLATE.format(
        short=_short_since(report.since), files=counted(report.files_judged, "file")
    )
    not_covered_heading = NOT_COVERED_HEADING_TEMPLATE.format(count=len(report.not_covered))
    not_covered = group_not_covered(report.not_covered)
    sections = (
        [header],
        _blocks_section(report),
        _moves_section(report),
        [not_covered_heading, *_indent(not_covered or [NONE_LINE])],
        _result_section(report),
    )
    return "\n\n".join("\n".join(section) for section in sections)


# [L0] Blocks Section: Counts Of New And Already-There Blocks, Then One Line Per New Block
def _blocks_section(report: AuditReport) -> list[str]:
    heading = BLOCKS_HEADING_TEMPLATE.format(
        new=len(report.blocks),
        old=report.preexisting_block_count,
        short=_short_since(report.since),
    )
    items = [
        f"{block.path}:{block.line} [{block.rule}] {block.symbol}: {block.message}"
        for block in _sorted_blocks(report)
    ]
    return [heading, *_indent(items or [NONE_LINE])]


# [L0] Moves Section: Count, Then Each Kind Under Its Plain-English Label
def _moves_section(report: AuditReport) -> list[str]:
    heading = MOVES_HEADING_TEMPLATE.format(count=len(report.moves))
    if not report.moves:
        return [heading, *_indent([NONE_LINE])]
    lines = [heading]
    for kind, group in groupby(_sorted_moves(report), key=attrgetter("kind")):
        kind_moves = list(group)
        lines.extend(_indent([f"{MOVE_LABELS[kind]} ({len(kind_moves)})"]))
        lines.extend(_indent([_move_line(move) for move in kind_moves], MOVE_LINE_INDENT))
    return lines


# [L0] Result Line: Clean Only When The Exit Code Is Zero, Otherwise Counts Of What Needs Review
def _result_section(report: AuditReport) -> list[str]:
    if audit_exit_code(report) == 0:
        return [RESULT_CLEAN]
    if not report.blocks and not report.moves:
        return [RESULT_INCOMPLETE_TEMPLATE.format(unread=counted(unread_count(report), "item"))]
    line = RESULT_REVIEW_TEMPLATE.format(
        blocks=counted(len(report.blocks), "block"), moves=counted(len(report.moves), "move")
    )
    return [line]


# [L0] Not-Covered Lines For Text: Real Gaps By Path First, Then One Count Per Unsupported Extension
def group_not_covered(entries: Sequence[NotCovered]) -> list[str]:
    gaps: list[str] = []
    unsupported: dict[str, int] = {}
    for item in sorted(entries):
        extension = unsupported_extension(item.reason)
        if extension is None:
            gaps.append(f"{item.path}: {item.reason}")
        else:
            unsupported[extension] = unsupported.get(extension, 0) + 1
    return [*gaps, *(_unsupported_line(ext, unsupported[ext]) for ext in sorted(unsupported))]


# [L1] One Grouped Line For Unsupported Files Of One Extension ("3 unsupported .md files")
def _unsupported_line(extension: str, count: int) -> str:
    if extension == NO_EXTENSION_LABEL:
        return f"{counted(count, 'unsupported file')} with no extension"
    return counted(count, f"unsupported {extension} file")


# [L3] A Count With Its Noun In The Right Number ("1 file", "2 files")
def counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


# [L0] Machine-Readable Report With The Same Groups
def render_json(report: AuditReport) -> dict[str, object]:
    return {
        "since": report.since,
        "files_judged": report.files_judged,
        "blocks": [_block_dict(block) for block in _sorted_blocks(report)],
        "preexisting_block_count": report.preexisting_block_count,
        "moves": [_move_dict(move) for move in _sorted_moves(report)],
        "not_covered": [
            {"path": item.path, "reason": item.reason} for item in sorted(report.not_covered)
        ],
        "exit_code": audit_exit_code(report),
    }


# [L0] Short Form Of The Since Commit For Headings
def _short_since(since: str) -> str:
    return since[:SHORT_SHA_LENGTH]


# [L0] Blocks In Stable Order (NamedTuple Fields Sort By Path, Line, Rule, Symbol, Message)
def _sorted_blocks(report: AuditReport) -> list[AuditBlock]:
    return sorted(report.blocks)


# [L0] Moves In Stable Order: Kind In Label Order, Then The Move's Own Fields
def _sorted_moves(report: AuditReport) -> list[Move]:
    return sorted(report.moves, key=_move_sort_key)


# [L0] Sort Key For A Move: Its Kind's Rank, Then The Move Itself; Unknown Kinds Raise KeyError
def _move_sort_key(move: Move) -> tuple[int, Move]:
    return (_KIND_RANK[move.kind], move)


# [L0] Indent Lines Under A Heading
def _indent(lines: Sequence[str], prefix: str = INDENT) -> list[str]:
    return [f"{prefix}{line}" for line in lines]


# [L0] One Move As A Text Line: Subject, Detail, Then Evidence In Brackets
def _move_line(move: Move) -> str:
    return f"{move.subject}: {move.detail} ({move.evidence})"


# [L0] One Block As A JSON Object
def _block_dict(block: AuditBlock) -> dict[str, object]:
    return {
        "path": block.path,
        "line": block.line,
        "rule": block.rule,
        "symbol": block.symbol,
        "message": block.message,
    }


# [L0] One Move As A JSON Object
def _move_dict(move: Move) -> dict[str, object]:
    return {
        "kind": move.kind,
        "subject": move.subject,
        "evidence": move.evidence,
        "detail": move.detail,
    }
