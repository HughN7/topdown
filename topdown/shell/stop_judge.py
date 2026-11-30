"""Stop-check judging: changed files against the base, under the stricter config (R5, R6, R7).

This turn's files are judged first; each file's verdict is cached by content, config and base
blob, so a warm Stop judges only what changed. Files not reached in the time budget are never
silently passed: the first stop blocks and the next one judges them first.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from topdown.core.config import load_config_from_toml
from topdown.core.config_tighten import same_rules, stricter_findings
from topdown.core.generated import is_generated_source
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules.llm08_index import partner_paths, skeleton_rows
from topdown.shell import runner
from topdown.shell.base_config import base_config_for
from topdown.shell.changed_diff import fresh_duplicates
from topdown.shell.config_walk import config_errors
from topdown.shell.git import BaseRef, changed_since_base, head_blob
from topdown.shell.git_blobs import prefetched_blobs
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook import APPROVED_ORIGINS, is_hookable_file
from topdown.shell.hook_basis import basis_for, is_excluded_under
from topdown.shell.hook_judge import judge_target
from topdown.shell.skeleton_cache import skeleton_index
from topdown.shell.stop_cache import (
    FileOutcome,
    cached_outcome,
    entry_for,
    load_unjudged,
    load_verdicts,
    outcome_key,
    save_unjudged,
    save_verdicts,
)
from topdown.shell.stop_outcome import StopJudgement, fold, outcome_of

# Fixed, not a config key, so config cannot loosen it; measured from the Stop start (limit 60 s).
STOP_BUDGET_S = 20.0
DUPLICATES_SKIPPED = "Topdown: cross-file duplicate check skipped: over time budget."
STOP_TOTAL_BUDGET_S = 40.0  # fixed like STOP_BUDGET_S: a hook past 60 s is a silent pass
UNCHECKED_BLOCK = (
    "Topdown: stop check incomplete: {count} file(s) not checked yet; "
    "they are checked first on the next stop."
)
UNCHECKED_PASSED = (
    "Topdown: stop check incomplete: {count} file(s) not checked (over time budget); "
    "the turn ended anyway: {names}; {check}."
)
UNCHECKED_LISTED = 5
REVIEW_FILES = 50
REVIEW_NOTICE = (
    "Topdown: {count} files changed since the trust point; "
    "a human should review and run topdown trust."
)
DUPLICATES_INCOMPLETE = (
    "Topdown: cross-file duplicate check incomplete: a file could not be read for the index."
)

__all__ = ["StopJudgement", "batched_base_blobs", "judge_changed"]


class _Work(NamedTuple):
    rel: str  # path relative to the git root: cache key, ordering and what the human is told
    path: Path
    session: runner.ScanSession | None = None
    parsed: ParsedFile | None = None


class _Run:
    """What one stop's judging has gathered: outcomes, unchecked paths, errors and the cache."""

    # [L2] Start With The Cache Read Once; A Read Error Is An Empty Cache
    def __init__(self, root: Path, base: BaseRef, start: float, errors: list[str]) -> None:
        self.root = root
        self.base = base
        self.start = start
        self.errors = errors
        self.outcomes: list[FileOutcome] = []
        self.unchecked: list[str] = []
        self._cache = load_verdicts(root)
        self._fresh: dict[str, dict[str, object]] = {}

    # [L2] Take A Cached Outcome For REL When KEY Matches; True On A Hit
    def hit(self, rel: str, key: str) -> bool:
        outcome = cached_outcome(self._cache, rel, key)
        if outcome is not None:
            self.outcomes.append(outcome)
        return outcome is not None

    # [L2] Keep A Fresh Outcome And Remember It In The Cache
    def add(self, rel: str, key: str, outcome: FileOutcome) -> None:
        self.outcomes.append(outcome)
        self._fresh[rel] = entry_for(key, outcome)

    # [L2] Persist The Cache (Only Paths Still Changed) And The Unchecked List; Failures Are Misses
    def save(self, rels: Sequence[str]) -> None:
        keep = set(rels)
        merged = {rel: item for rel, item in {**self._cache, **self._fresh}.items() if rel in keep}
        if self._fresh or len(merged) != len(self._cache):
            save_verdicts(self.root, merged)
        if frozenset(self.unchecked) != load_unjudged(self.root):
            save_unjudged(self.root, sorted(self.unchecked))


# [L0] Base Blobs Of The Changed Files Read In One Batched Git Call, For The Block's Duration
@contextmanager
def batched_base_blobs(root: Path, base: BaseRef, sources: frozenset[Path]) -> Iterator[None]:
    rels = sorted({_rel_to(root, path.resolve()) for path in sources} - {""})
    with prefetched_blobs(root, base.ref, rels):
        yield


# [L0] Judge The Changed Source Files Against The Base; (None, Reason) When A Group Cannot Be Read
def judge_changed(
    root: Path,
    base: BaseRef,
    sources: frozenset[Path],
    *,
    start: float,
    report_only: bool = False,
) -> tuple[StopJudgement | None, str | None]:
    by_resolved = {path.resolve(): path for path in sources}  # governance follows the repo path
    # No session: every source is unscanned. Only the changed files are parsed here.
    sessions, _ = runner.scan_grouped([str(root)], parse_only=frozenset(by_resolved))
    run = _Run(root, base, start, config_errors(root))
    work = _work_items(sessions, by_resolved, root)
    for entry in _prioritised(work, root):
        _judge_one(entry, run)
    extra: list[Violation] = []
    notices: list[str] = []
    for session in sessions:
        if any(item.session is session for item in work):
            found, notice = _duplicates_for(
                session, base, frozenset(by_resolved), root=root, start=start
            )
            extra.extend(found)
            notices.extend(notice)
    run.save([item.rel for item in work])
    notices.extend(_incomplete_lines(run.unchecked, report_only=report_only))
    notices.extend(_review_lines(len(sources), base))
    folded = fold(run.outcomes, extra, base)
    return folded._replace(
        config_errors=tuple(dict.fromkeys(run.errors)),
        notices=tuple(dict.fromkeys(notices)),
        unchecked=tuple(run.unchecked),
    ), None


# [L1] Every Governed Changed File As A Work Item: Scanned Ones Carry Their Parse, The Rest Do Not
def _work_items(
    sessions: Sequence[runner.ScanSession], by_resolved: Mapping[Path, Path], root: Path
) -> list[_Work]:
    parses: dict[Path, tuple[runner.ScanSession, ParsedFile]] = {}
    for session in sessions:
        parses.update(
            {Path(parsed.abs_path_str).resolve(): (session, parsed) for parsed in session.parsed}
        )
    work: list[_Work] = []
    for key, path in by_resolved.items():
        found = parses.get(key)
        if found is not None and _config_for(path) is not None:
            work.append(_Work(_rel_to(root, key), path, *found))
        else:
            work.append(_Work(_rel_to(root, key), path))
    return work


# [L1] This Turn's Files First (Those Differing From HEAD), Then Older Ones; Earlier Leftovers Lead
def _prioritised(work: Sequence[_Work], root: Path) -> list[_Work]:
    # Why: files differing from HEAD (staged, unstaged, untracked) are this turn's edits.
    changed, _ = changed_since_base(root, BaseRef("HEAD", "head"), resolved=True)
    dirty = frozenset(_rel_to(root, path) for path in changed or ())
    carried = load_unjudged(root)
    # Tiers: dirty and left over, dirty, left over only, the rest; each ordered by path.
    return sorted(
        work,
        key=lambda entry: ((entry.rel not in dirty) * 2 + (entry.rel not in carried), entry.rel),
    )


# [L1] Judge One Work Item, Or Leave It Unchecked When A Miss Arrives After The Budget Is Spent
def _judge_one(work_entry: _Work, run: _Run) -> None:
    if work_entry.parsed is None or work_entry.session is None:
        _judge_unscanned(work_entry.path, work_entry.rel, run)
        return
    target = Path(work_entry.parsed.abs_path_str)
    basis = basis_for(target, work_entry.session.config)
    blob = head_blob(target, basis.base.ref)
    key = outcome_key(
        work_entry.parsed.raw_source,
        (basis.current, basis.baseline, work_entry.session.config),
        f"{blob.status}:{blob.text}",
    )
    if run.hit(work_entry.rel, key):
        return
    if _over_total(run.start):
        run.unchecked.append(work_entry.rel)
        return
    judged = judge_target(target, work_entry.parsed, basis)
    run.add(
        work_entry.rel,
        key,
        outcome_of(work_entry.parsed, work_entry.session.config, judged, run.base),
    )


# [L3] The Over-Budget Lines: Block Text On A First Stop, A Pass-With-Notice Under The Loop Guard
def _incomplete_lines(paths: Sequence[str], *, report_only: bool) -> list[str]:
    if not paths:
        return []
    listed = list(paths[:UNCHECKED_LISTED])
    more = len(paths) - len(listed)
    names = ", ".join(listed) + (f", and {more} more" if more > 0 else "")
    check = f"run `topdown check {' '.join(listed)}`" + (" for the first few" if more > 0 else "")
    if report_only:
        return [UNCHECKED_PASSED.format(count=len(paths), names=names, check=check)]
    return [UNCHECKED_BLOCK.format(count=len(paths)), f"  not checked: {names}; {check}."]


# [L3] The Human-Review Line When Many Files Are New Against A Trust Point Or No Base
def _review_lines(count: int, base: BaseRef) -> list[str]:
    if count > REVIEW_FILES and (base.ref is None or base.source == "trust"):
        return [REVIEW_NOTICE.format(count=count)]
    return []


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


# [L2] A Changed File The Scan Skipped: Judged Only When Governed, Unless Excluded Or Generated
def _judge_unscanned(path: Path, rel: str, run: _Run) -> None:
    if not is_hookable_file(path):
        return  # deleted on disk, or a declaration file
    config_path = _config_for(path)
    if config_path is None:
        config, error = load_config_from_toml(None, run.root.resolve().as_posix())
    else:
        config, error = runner.load_effective_config(path.parent, config_path)
    if error is not None:
        run.errors.append(
            f"{runner.relative_posix(config_path or path.parent, run.root.resolve())}: {error}"
        )
        return
    basis = basis_for(path, config)
    ungoverned = config_path is None
    if (ungoverned and basis.origin not in APPROVED_ORIGINS) or is_excluded_under(basis):
        return  # no config on disk or at the base governs it, or both exclude it
    text = path.read_text(encoding="utf-8", errors="replace")
    blob = head_blob(path, run.base.ref)
    at_base = blob.status == "tracked" and is_generated_source(blob.text, path.name)
    if at_base and is_generated_source(text, path.name):
        return
    key = outcome_key(text, (basis.current, basis.baseline, config), f"{blob.status}:{blob.text}")
    if run.hit(rel, key):
        return
    if _over_total(run.start):
        run.unchecked.append(rel)
        return
    parsed = build_parsed_file(text, basis.rel_current, str(path), probe_grammar_facts())
    judged = judge_target(path, parsed, basis)
    run.add(rel, key, outcome_of(parsed, config, judged, run.base))


# [L3] The topdown.toml Governing A File By Its Repo Path (Not Its Resolved Path), Walking Upward
def _config_for(path: Path) -> Path | None:
    for folder in (path.parent, *path.parent.parents):
        candidate = folder / runner.CONFIG_FILENAME
        if candidate.is_file():
            return candidate
    return None


# [L3] Whether The Whole-Stop Budget Is Spent (The Clock Is Read Here)
def _over_total(start: float) -> bool:
    return expired(Deadline(start, STOP_TOTAL_BUDGET_S), monotonic())
