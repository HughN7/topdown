"""One judged file as the Stop check keeps it, and the fold of all of them into one judgement."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from topdown.core.balance_trade import trade_line
from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.balance import balance_of, merge_tallies, tally_balance
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.waiver_gate import waiver_key
from topdown.shell.git import BaseRef, head_blob
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_judge import JudgedFile
from topdown.shell.stop_cache import FileOutcome


class StopJudgement(NamedTuple):
    verdict: HookVerdict
    pending: tuple[tuple[str, int, str], ...]
    trade: str
    files: int
    config_errors: tuple[str, ...] = ()
    notices: tuple[str, ...] = ()
    unchecked: tuple[str, ...] = ()
    duplicates_unfinished: bool = False


# [L1] A Judged File As The Fold Needs It: Verdict, Pending Waiver Rows, Balance Before And After
def outcome_of(
    parsed: ParsedFile, config: TopdownConfig, judged: JudgedFile, base: BaseRef
) -> FileOutcome:
    lines = parsed.raw_source.split("\n")
    pending = tuple(
        (parsed.rel_posix_path, line, waiver_key(lines[line - 1]) or "") for line in judged.pending
    )
    before = tally_balance(_base_parsed(parsed, base), config)
    return FileOutcome(judged.verdict, pending, before, tally_balance((parsed,), config))


# [L1] One Judgement For All Files: Verdicts Fold, Pending Waivers List, Trade Uses Base Versions
def fold(
    outcomes: Sequence[FileOutcome], extra: Sequence[Violation], base: BaseRef
) -> StopJudgement:
    verdicts = [entry.verdict for entry in outcomes]
    found = list(extra)
    notices = [base.notice] if base.ref is None and base.notice else []
    for verdict in verdicts:
        found.extend((*verdict.blocking, *verdict.context))
        notices.extend(verdict.notices)
    merged = HookVerdict(
        blocking=tuple(item for item in found if item.level == "block"),
        context=tuple(item for item in found if item.level == "warn"),
        notices=tuple(notices),
        preexisting=sum(verdict.preexisting for verdict in verdicts),
        syntax_blocked=any(verdict.syntax_blocked for verdict in verdicts),
        partial=any(verdict.partial for verdict in verdicts),
        skipped=_flat(verdict.skipped for verdict in verdicts),
    )
    pending = _flat(entry.pending for entry in outcomes)
    before = balance_of(merge_tallies(entry.before for entry in outcomes))
    after = balance_of(merge_tallies(entry.after for entry in outcomes))
    return StopJudgement(merged, pending, trade_line(before, after), len(outcomes))


# [L3] The Items Of Every Group, In Order
def _flat[T](groups: Iterable[Iterable[T]]) -> tuple[T, ...]:
    items: list[T] = []
    for group in groups:
        items.extend(group)
    return tuple(items)


# [L3] The Base Version Of A File When It Has One (Untracked And Unreadable Files Have None)
def _base_parsed(parsed: ParsedFile, base: BaseRef) -> tuple[ParsedFile, ...]:
    blob = head_blob(Path(parsed.abs_path_str), base.ref)
    if blob.status != "tracked":
        return ()
    return (
        build_parsed_file(
            blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
        ),
    )


# [L2] The Merged Judgement Of Two Groups Of Files (The First One's Trade Line Is Kept)
def merge_judgements(first: StopJudgement, second: StopJudgement) -> StopJudgement:
    one, two = first.verdict, second.verdict
    verdict = one._replace(
        blocking=(*one.blocking, *two.blocking),
        context=(*one.context, *two.context),
        notices=(*one.notices, *two.notices),
        preexisting=one.preexisting + two.preexisting,
        skipped=(*one.skipped, *two.skipped),
        syntax_blocked=one.syntax_blocked or two.syntax_blocked,
        partial=one.partial or two.partial,
    )
    return StopJudgement(
        verdict,
        (*first.pending, *second.pending),
        first.trade or second.trade,
        first.files + second.files,
        (*first.config_errors, *second.config_errors),
        (*first.notices, *second.notices),
        (*first.unchecked, *second.unchecked),
        first.duplicates_unfinished or second.duplicates_unfinished,
    )
