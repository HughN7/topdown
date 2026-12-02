"""Plain, frozen data types shared by the audit classifiers, git readers, and renderers."""

from __future__ import annotations

from typing import Literal, NamedTuple

COULD_NOT_READ = "could not read"
UNSUPPORTED_REASON_HEAD = "not a supported source file"
# Why: the extension label the shell gives a name with no suffix (`describe_file_extension`).
NO_EXTENSION_LABEL = "(no ext)"

MoveKind = Literal[
    "waiver_added",
    "waiver_moved",
    "config_loosened",
    "loosened_to_pass",
    "config_deleted",
    "trust_moved",
    "trust_deleted",
    "ref_moved",
    "topdown_dir_deleted",
    "settings_changed",
    "env_recorded",
    "generated_added",
    "worktree_unjudged",
]


class Move(NamedTuple):
    """One thing an agent did that a human should look at, with where the proof is."""

    kind: MoveKind
    subject: str
    evidence: str
    detail: str


class NotCovered(NamedTuple):
    """A path no check judged, and why."""

    path: str
    reason: str


class AuditBlock(NamedTuple):
    """A block-level finding in a judged file that was not present at the `--since` commit."""

    path: str
    line: int
    rule: str
    symbol: str
    message: str


class WaiverSighting(NamedTuple):
    """One `topdown-ignore` directive: its `waiver_key` text and the symbol it sits on."""

    path: str
    line: int
    key: str
    symbol: str


class RefMove(NamedTuple):
    """One reflog entry that moved a ref (`reason` is the reflog message, e.g. `update-ref`)."""

    ref: str
    old: str
    new: str
    reason: str


class AuditReport(NamedTuple):
    """Everything one audit run found."""

    since: str
    blocks: tuple[AuditBlock, ...]
    preexisting_block_count: int
    moves: tuple[Move, ...]
    not_covered: tuple[NotCovered, ...]
    files_judged: int


# [L0] Exit Code Of A Report: 0 When Clean, 2 When There Are Blocks, Moves Or Unread Things
def audit_exit_code(report: AuditReport) -> int:
    if report.blocks or report.moves or unread_count(report):
        return 2
    return 0


# [L0] How Many Not-Covered Entries Are Things The Audit Could Not Read (It Never Calls That Clean)
def unread_count(report: AuditReport) -> int:
    return sum(1 for item in report.not_covered if item.reason.startswith(COULD_NOT_READ))


# [L0] The Reason A Path Is Not Judged Because It Is Not A Supported Source File
def unsupported_reason(extension: str) -> str:
    return f"{UNSUPPORTED_REASON_HEAD} ({extension})"


# [L0] The Extension Named In An Unsupported-File Reason ("(.md)" Gives ".md"), Else None
def unsupported_extension(reason: str) -> str | None:
    prefix = f"{UNSUPPORTED_REASON_HEAD} ("
    if reason.startswith(prefix) and reason.endswith(")"):
        return reason[len(prefix) : -1]
    return None
