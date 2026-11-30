"""Stop-check judging: changed files against the base, under the stricter config (R5, R6, R7)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from topdown.core.balance_trade import trade_line
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_tighten import same_rules, stricter_findings
from topdown.core.generated import is_generated_source
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.balance import BalanceTally, balance_of, merge_tallies, tally_balance
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.waiver_gate import waiver_key
from topdown.core.rules.llm08_index import partner_paths, skeleton_rows
from topdown.shell import runner
from topdown.shell.base_config import base_config_for
from topdown.shell.changed_diff import fresh_duplicates
from topdown.shell.config_walk import config_errors
from topdown.shell.git import BaseRef, head_blob
from topdown.shell.git_blobs import prefetched_blobs
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook import APPROVED_ORIGINS, is_hookable_file
from topdown.shell.hook_basis import basis_for, is_excluded_under
from topdown.shell.hook_judge import JudgedFile, judge_target
from topdown.shell.skeleton_cache import skeleton_index

# Fixed, not a config key, so config cannot loosen it; measured from the Stop start (limit 60 s).
STOP_BUDGET_S = 20.0
DUPLICATES_SKIPPED = "Topdown: cross-file duplicate check skipped: over time budget."
STOP_TOTAL_BUDGET_S = 40.0  # fixed like STOP_BUDGET_S: a hook past 60 s is a silent pass
UNCHECKED = (
    "Topdown: stop check incomplete: {count} changed file(s) not checked (over time budget): "
    "{names}; run `topdown check --changed` to see them."
)
UNCHECKED_LISTED = 5
DUPLICATES_INCOMPLETE = (
    "Topdown: cross-file duplicate check incomplete: a file could not be read for the index."
)


class StopJudgement(NamedTuple):
    verdict: HookVerdict
    pending: tuple[tuple[str, int, str], ...]
    trade: str
    files: int
    config_errors: tuple[str, ...] = ()
    notices: tuple[str, ...] = ()


class _Judged(NamedTuple):
    parsed: ParsedFile
    config: TopdownConfig
    result: JudgedFile


# [L0] Base Blobs Of The Changed Files Read In One Batched Git Call, For The Block's Duration
@contextmanager
def batched_base_blobs(root: Path, base: BaseRef, sources: frozenset[Path]) -> Iterator[None]:
    rels = sorted({_rel_to(root, path.resolve()) for path in sources} - {""})
    with prefetched_blobs(root, base.ref, rels):
        yield


# [L0] Judge The Changed Source Files Against The Base; (None, Reason) When A Group Cannot Be Read
def judge_changed(
    root: Path, base: BaseRef, sources: frozenset[Path], *, start: float
) -> tuple[StopJudgement | None, str | None]:
    by_resolved = {path.resolve(): path for path in sources}  # governance follows the repo path
    # No session: every source is unscanned. Only the changed files are parsed here.
    sessions, _ = runner.scan_grouped([str(root)], parse_only=frozenset(by_resolved))
    judged: list[_Judged] = []
    extra: list[Violation] = []
    notices: list[str] = []
    errors = config_errors(root)
    scanned: set[Path] = set()
    unchecked: list[str] = []
    for session in sessions:
        mine = sorted(
            (
                item
                for item in session.parsed
                if _resolved(item) in by_resolved
                and _config_for(by_resolved[_resolved(item)]) is not None
            ),
            key=lambda item: item.rel_posix_path,
        )
        scanned.update(_resolved(item) for item in mine)
        done, left = _judge_items(session, mine, start, base)
        judged.extend(done)
        unchecked.extend(left)
        if mine:
            found, notice = _duplicates_for(
                session, base, frozenset(by_resolved), root=root, start=start
            )
            extra.extend(found)
            notices.extend(notice)
    rest = sorted(path for key, path in by_resolved.items() if key not in scanned)
    for position, path in enumerate(rest):
        if _over_total(start):
            unchecked.extend(runner.relative_posix(item, root) for item in rest[position:])
            break
        found, reason = _judge_unscanned(path, base, root)
        if reason is not None:
            errors.append(reason)
        judged.extend(found)
    if unchecked:
        notices.append(_unchecked_notice(unchecked))
    folded = _fold(judged, extra, base)
    return folded._replace(
        config_errors=tuple(dict.fromkeys(errors)), notices=tuple(dict.fromkeys(notices))
    ), None


# [L1] Each Governed Changed File Judged In Order Until The Whole-Stop Budget Is Spent
def _judge_items(
    session: runner.ScanSession, items: Sequence[ParsedFile], start: float, base: BaseRef
) -> tuple[list[_Judged], list[str]]:
    judged: list[_Judged] = []
    for position, item in enumerate(items):
        if _over_total(start):
            return judged, [entry.rel_posix_path for entry in items[position:]]
        target = Path(item.abs_path_str)
        outcome = judge_target(target, item, basis_for(target, session.config, base))
        judged.append(_Judged(item, session.config, outcome))
    return judged, []


# [L3] The Over-Budget Notice: How Many Files, And The First Few By Path
def _unchecked_notice(paths: Sequence[str]) -> str:
    shown = ", ".join(paths[:UNCHECKED_LISTED])
    if len(paths) > UNCHECKED_LISTED:
        shown += f", and {len(paths) - UNCHECKED_LISTED} more"
    return UNCHECKED.format(count=len(paths), names=shown)


# [L3] A Path Relative To The Git Root, POSIX Style ("" When It Lies Outside)
def _rel_to(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return ""


# [L1] Cross-File Duplicates Of The Changed Files: Partners From The Cache Index, Never Silent
def _duplicates_for(
    session: runner.ScanSession,
    base: BaseRef,
    changed: frozenset[Path],
    *,
    root: Path,
    start: float,
) -> tuple[tuple[Violation, ...], tuple[str, ...]]:
    deadline = Deadline(start, STOP_BUDGET_S)
    if expired(deadline, monotonic()) or _over_total(start):
        return (), (DUPLICATES_SKIPPED,)  # no point hashing every unchanged file
    unchanged = [path for path in session.targets.files if path.resolve() not in changed]
    index = skeleton_index(root, session.config_root, unchanged, deadline=deadline)
    if expired(deadline, monotonic()):
        return (), (DUPLICATES_SKIPPED,)
    if not index.complete:
        return (), (DUPLICATES_INCOMPLETE,)
    mine = {parsed.rel_posix_path: skeleton_rows(parsed) for parsed in session.parsed}
    wanted = partner_paths(mine, index.rows)
    partners = _parse_partners(unchanged, wanted, session.config_root)
    if partners is None:
        return (), (DUPLICATES_INCOMPLETE,)
    both = (*session.parsed, *partners)
    return _stricter_duplicates(both, session, base, changed), ()


# [L2] The Partner Files Parsed (Those Whose Root-Relative Path Is Wanted)
def _parse_partners(
    paths: Sequence[Path], wanted: frozenset[str], config_root: Path
) -> tuple[ParsedFile, ...] | None:
    parsed: list[ParsedFile] = []
    for path in paths:
        rel = runner.relative_posix(path, config_root)
        if rel not in wanted:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None  # a partner vanished after the index read: the pass is incomplete
        parsed.append(build_parsed_file(text, rel, str(path.resolve()), probe_grammar_facts()))
    return tuple(parsed)


# [L2] Duplicate Findings Under The Stricter Of The On-Disk And The Approved Config (R7)
def _stricter_duplicates(
    parsed_files: Sequence[ParsedFile],
    session: runner.ScanSession,
    base: BaseRef,
    changed: frozenset[Path],
) -> tuple[Violation, ...]:
    current = fresh_duplicates(parsed_files, session.config, base.ref, changed)
    approved = base_config_for(session.config_root, base, session.config).config
    if same_rules(session.config, approved) and session.config.overrides == approved.overrides:
        return current
    earlier = fresh_duplicates(parsed_files, approved, base.ref, changed)
    paths = dict.fromkeys(entry.path for entry in (*current, *earlier))
    merged: list[Violation] = []
    for path in paths:  # the merge key has no path, so merge one file at a time
        merged.extend(
            stricter_findings(
                [entry for entry in current if entry.path == path],
                [entry for entry in earlier if entry.path == path],
            )
        )
    return tuple(merged)


# [L1] A Changed File The Scan Skipped: Judged Only When Governed, Unless Excluded Or Generated
def _judge_unscanned(path: Path, base: BaseRef, root: Path) -> tuple[list[_Judged], str | None]:
    if not is_hookable_file(path):
        return [], None  # deleted on disk, or a declaration file
    config_path = _config_for(path)
    if config_path is None:
        config, error = load_config_from_toml(None, root.resolve().as_posix())
    else:
        config, error = runner.load_effective_config(path.parent, config_path)
    if error is not None:
        return [], f"{runner.relative_posix(config_path or path.parent, root.resolve())}: {error}"
    basis = basis_for(path, config, base)
    ungoverned = config_path is None
    if (ungoverned and basis.origin not in APPROVED_ORIGINS) or is_excluded_under(basis):
        return [], None  # no config on disk or at the base governs it, or both exclude it
    text = path.read_text(encoding="utf-8", errors="replace")
    blob = head_blob(path, base.ref)
    at_base = blob.status == "tracked" and is_generated_source(blob.text, path.name)
    if at_base and is_generated_source(text, path.name):
        return [], None
    parsed = build_parsed_file(text, basis.rel_current, str(path), probe_grammar_facts())
    return [_Judged(parsed, config, judge_target(path, parsed, basis))], None


# [L3] The topdown.toml Governing A File By Its Repo Path (Not Its Resolved Path), Walking Upward
def _config_for(path: Path) -> Path | None:
    for folder in (path.parent, *path.parent.parents):
        candidate = folder / runner.CONFIG_FILENAME
        if candidate.is_file():
            return candidate
    return None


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


# [L3] Whether The Whole-Stop Budget Is Spent (The Clock Is Read Here)
def _over_total(start: float) -> bool:
    return expired(Deadline(start, STOP_TOTAL_BUDGET_S), monotonic())
