"""Stop-check judging: changed files against the base, under the stricter config (R5, R6, R7)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from topdown.core.balance_trade import trade_line
from topdown.core.config import TopdownConfig
from topdown.core.generated import is_generated_source
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.balance import BalanceTally, balance_of, merge_tallies, tally_balance
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.waiver_gate import waiver_key
from topdown.shell import runner
from topdown.shell.changed_diff import fresh_duplicates
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.git import BaseRef, head_blob
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_basis import basis_for, is_excluded_under
from topdown.shell.hook_judge import JudgedFile, judge_target


class StopJudgement(NamedTuple):
    verdict: HookVerdict
    pending: tuple[tuple[str, int, str], ...]
    trade: str
    files: int


class _Judged(NamedTuple):
    parsed: ParsedFile
    config: TopdownConfig
    result: JudgedFile


# [L0] Judge The Changed Source Files Against The Base; (None, Reason) When A Group Cannot Be Read
def judge_changed(
    root: Path, base: BaseRef, sources: frozenset[Path]
) -> tuple[StopJudgement | None, str | None]:
    sessions, _ = runner.scan_grouped([str(root)])  # no session: every source is unscanned
    judged: list[_Judged] = []
    extra: list[Violation] = []
    scanned: set[Path] = set()
    for session in sessions:
        mine = tuple(item for item in session.parsed if _resolved(item) in sources)
        scanned.update(_resolved(item) for item in mine)
        for item in mine:
            target = Path(item.abs_path_str)
            result = judge_target(target, item, basis_for(target, session.config))
            judged.append(_Judged(item, session.config, result))
        if mine:
            extra.extend(fresh_duplicates(session.parsed, session.config, base.ref, sources))
    for path in sorted(sources - scanned):
        found, reason = _judge_unscanned(path, root, base)
        if reason is not None:
            return None, reason
        judged.extend(found)
    return _fold(judged, extra, base), None


# [L1] A Changed File The Scan Skipped: Judged Unless Excluded At Both Ends Or Generated At Both
def _judge_unscanned(path: Path, root: Path, base: BaseRef) -> tuple[list[_Judged], str | None]:
    if not path.is_file() or _in_skipped_dir(path, root):
        return [], None  # deleted on disk, or a directory the scan never enters
    config, error = runner.load_effective_config(path.parent, None)
    if error is not None:
        return [], error
    basis = basis_for(path, config)
    if is_excluded_under(basis):
        return [], None
    text = path.read_text(encoding="utf-8", errors="replace")
    blob = head_blob(path, base.ref)
    at_base = blob.status == "tracked" and is_generated_source(blob.text, path.name)
    if at_base and is_generated_source(text, path.name):
        return [], None
    parsed = build_parsed_file(text, basis.rel_current, str(path), probe_grammar_facts())
    return [_Judged(parsed, config, judge_target(path, parsed, basis))], None


# [L3] True When A Path Sits In A Directory Discovery Never Scans
def _in_skipped_dir(path: Path, root: Path) -> bool:
    try:
        parts = path.resolve().relative_to(root.resolve()).parts[:-1]
    except ValueError:
        return False
    return any(is_skipped_dir_name(part) for part in parts)


# [L3] The Resolved Absolute Path Of A Parsed File
def _resolved(parsed: ParsedFile) -> Path:
    return Path(parsed.abs_path_str).resolve()


# [L1] One Judgement For All Files: Verdicts Fold, Pending Waivers List, Trade Uses Base Versions
def _fold(judged: Sequence[_Judged], extra: Sequence[Violation], base: BaseRef) -> StopJudgement:
    verdicts = [entry.result.verdict for entry in judged]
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
    pending = _flat(_pending_rows(entry) for entry in judged)
    return StopJudgement(merged, pending, _trade(judged, base), len(judged))


# [L3] The Items Of Every Group, In Order
def _flat[T](groups: Iterable[Iterable[T]]) -> tuple[T, ...]:
    items: list[T] = []
    for group in groups:
        items.extend(group)
    return tuple(items)


# [L3] (Path, Line, Waiver Key) For Each Pending Directive Of One File
def _pending_rows(entry: _Judged) -> list[tuple[str, int, str]]:
    lines = entry.parsed.raw_source.split("\n")
    return [
        (entry.parsed.rel_posix_path, line, waiver_key(lines[line - 1]) or "")
        for line in entry.result.pending
    ]


# [L2] The Balance Trade Line From The Base-Ref Versions Against The On-Disk Versions
def _trade(judged: Sequence[_Judged], base: BaseRef) -> str:
    before: list[BalanceTally] = []
    after: list[BalanceTally] = []
    configs = {id(entry.config): entry.config for entry in judged}
    for key, config in configs.items():
        mine = tuple(entry.parsed for entry in judged if id(entry.config) == key)
        after.append(tally_balance(mine, config))
        before.append(tally_balance(_base_parsed(mine, base), config))
    return trade_line(balance_of(merge_tallies(before)), balance_of(merge_tallies(after)))


# [L3] The Base Version Of Each File That Has One (Untracked And Unreadable Files Have None)
def _base_parsed(touched: Sequence[ParsedFile], base: BaseRef) -> tuple[ParsedFile, ...]:
    rows: list[ParsedFile] = []
    for parsed in touched:
        blob = head_blob(Path(parsed.abs_path_str), base.ref)
        if blob.status != "tracked":
            continue
        rows.append(
            build_parsed_file(
                blob.text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
            )
        )
    return tuple(rows)
