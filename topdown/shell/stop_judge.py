"""Stop-check judging: changed files against the base, under the stricter config (R5, R6, R7).

This turn's files are judged first; each file's verdict is cached by content, config and base
blob, so a warm Stop judges only what changed. Files not reached in the time budget are never
silently passed: the first stop blocks and the next one judges them first.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_tighten import same_rules, stricter_findings
from topdown.core.generated import is_generated_source
from topdown.core.hook_config import Deadline, expired
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules.llm08_index import partner_paths, skeleton_rows
from topdown.shell import runner
from topdown.shell.base_config import base_config_for
from topdown.shell.changed_diff import fresh_duplicates
from topdown.shell.config_origin import stricter_than_disk_notes
from topdown.shell.config_walk import config_errors
from topdown.shell.duplicate_cache import duplicates_key, load_duplicates, save_duplicates
from topdown.shell.git import BaseRef, _run_git, changed_since_base, head_blob, resolve_commit
from topdown.shell.git_blobs import cached_blob, prefetched_blobs
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook import APPROVED_ORIGINS, is_hookable_file
from topdown.shell.hook_basis import HookBasis, basis_for, is_excluded_under
from topdown.shell.hook_judge import judge_target
from topdown.shell.skeleton_cache import skeleton_index
from topdown.shell.stop_cache import (
    FileOutcome,
    Unjudged,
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
# One deadline for the whole stop, fixed like STOP_BUDGET_S; every phase checks it, because a
# hook killed at 60 s is a silent pass.
STOP_TOTAL_BUDGET_S = 35.0
UNCHECKED_BLOCK = (
    "Topdown: stop check incomplete: {count} file(s) not checked yet; "
    "they are checked first on the next stop."
)
UNCHECKED_PASSED = (
    "Topdown: stop check incomplete: {count} file(s) not checked (over time budget); "
    "the turn ended anyway: {names}; {check}."
)
DUPLICATES_BLOCK = (
    "Topdown: stop check incomplete: the duplicate check did not finish; "
    "it runs first on the next stop."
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
    def __init__(
        self, root: Path, base: BaseRef, start: float, *, errors: list[str], changed: Iterable[Path]
    ) -> None:
        self.root = root
        self.base = base
        self.start = start
        self.errors = errors
        self.outcomes: dict[str, FileOutcome] = {}
        self.unchecked: list[str] = []
        self.order_notes: list[str] = []
        self.duplicates_unfinished = False
        self.left = load_unjudged(root)
        # Why: the base blob of a path is fixed by the base commit and the path, so one rev-parse
        # replaces a git call per file; an unresolvable base gets a key that never matches.
        commit = resolve_commit(root, base.ref) if base.ref is not None else "no-base"
        self.stamp = (commit or f"unresolved-{monotonic()}", probe_grammar_facts())
        self.changed = frozenset(path.resolve() for path in changed)
        self._cache = load_verdicts(root)
        self._fresh: dict[str, dict[str, object]] = {}
        self._matches: str | None = None

    # [L2] The Cache Key Of One File: Its Text, Its Configs, The Base Commit, The Grammars, And
    # (Only For A File Not In The Base) The Renames And Deletions Its Base Came From
    def key(self, rel: str, text: str, configs: tuple[object, ...]) -> str:
        in_base = cached_blob(self.root, self.base.ref, rel) is not None
        if not in_base and self._matches is None:  # listed once per stop, not once per file
            self._matches = base_matches(self.root, self.base.ref)
        matches = "" if in_base or self._matches is None else self._matches
        return outcome_key(text, (*configs, self.stamp[1]), self.stamp[0], matches)

    # [L2] Take A Cached Outcome For REL When KEY Matches; True On A Hit
    def hit(self, rel: str, key: str) -> bool:
        outcome = cached_outcome(self._cache, rel, key)
        if outcome is not None:
            self.outcomes[rel] = outcome
        return outcome is not None

    # [L2] Keep The Provenance Notes Of A Judged File's Basis; An Equal Config Adds Nothing
    def note_order(self, basis: HookBasis) -> None:
        self.order_notes.extend(stricter_than_disk_notes(basis, Path(basis.current.root_posix)))

    # [L2] Keep A Fresh Outcome And Remember It In The Cache
    def add(self, rel: str, key: str, outcome: FileOutcome) -> None:
        self.outcomes[rel] = outcome
        self._fresh[rel] = entry_for(key, outcome)

    # [L2] The Outcomes In Path Order, So Cold And Warm Stops Print The Same Findings
    def ordered(self) -> list[FileOutcome]:
        return [self.outcomes[rel] for rel in sorted(self.outcomes)]

    # [L2] Persist The Cache (Only Paths Still Changed) And The Left-Over List; Failures Are Misses
    def save(self, rels: Sequence[str]) -> None:
        keep = set(rels)
        merged = {rel: item for rel, item in {**self._cache, **self._fresh}.items() if rel in keep}
        if self._fresh or len(merged) != len(self._cache):
            save_verdicts(self.root, merged)
        now = Unjudged(frozenset(self.unchecked), self.duplicates_unfinished)
        if now != self.left:
            save_unjudged(self.root, now)


# [L0] Base Blobs Of The Changed Files Read In One Batched Git Call, For The Block's Duration
@contextmanager
def batched_base_blobs(root: Path, base: BaseRef, sources: frozenset[Path]) -> Iterator[None]:
    rels = sorted({_rel_to(root, path.resolve()) for path in sources} - {""})
    with prefetched_blobs(root, base.ref, rels):
        yield


# [L1] The Renames And Deletions Against The Base As One Text, From One Git Call Per Stop (A
# Failed Listing Never Matches A Cached Entry; No Base Matches Nothing)
def base_matches(root: Path, ref: str | None) -> str:
    if ref is None:
        return ""
    out, rc = _run_git(root, ("diff", "-M", "--name-status", "-z", ref))
    if out is None or rc != 0:
        return f"unlisted-{monotonic()}"
    return "\n".join(_rename_and_delete_records(out.decode("utf-8", errors="replace")))


# [L2] The Rename And Delete Records Of `--name-status -z` (Modified And Added Ones Left Out)
def _rename_and_delete_records(text: str) -> tuple[str, ...]:
    tokens = text.split("\x00")
    records: list[str] = []
    index = 0
    while index < len(tokens) and tokens[index]:
        status = tokens[index]
        width = 3 if status.startswith("R") else 2  # a rename carries its old and new path
        if status[0] in "RD":
            records.append("\t".join(tokens[index : index + width]))
        index += width
    return tuple(sorted(records))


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
    run = _Run(root, base, start, errors=config_errors(root), changed=by_resolved)
    work = _work_items(sessions, by_resolved, root)
    extra: list[Violation] = []
    notices: list[str] = []
    if run.left.duplicates:  # Why: a duplicate pass cut short last time runs before the files
        extra.extend(_duplicate_pass(sessions, work, run, notices))
    for entry in _prioritised(work, root, run.left.paths):
        _judge_one(entry, run)
    if not run.left.duplicates:
        extra.extend(_duplicate_pass(sessions, work, run, notices))
    run.save([entry.rel for entry in work])
    notices.extend(run.order_notes)  # Why: one line per distinct notice; tail output dedupes too
    notices.extend(_incomplete_lines(run, report_only=report_only))
    notices.extend(_review_lines(len(run.outcomes) + len(run.unchecked), base))
    folded = fold(run.ordered(), extra, base)
    return folded._replace(
        config_errors=tuple(dict.fromkeys(run.errors)),
        notices=tuple(dict.fromkeys(notices)),
        unchecked=tuple(run.unchecked),
        duplicates_unfinished=run.duplicates_unfinished,
    ), None


# [L1] The Cross-File Duplicate Findings Of Every Group; A Pass Cut For Time Is Marked Unfinished
def _duplicate_pass(
    sessions: Sequence[runner.ScanSession],
    work: Sequence[_Work],
    run: _Run,
    notices: list[str],
) -> list[Violation]:
    extra: list[Violation] = []
    for session in sessions:
        if not any(entry.session is session for entry in work):
            continue
        found, notice = _duplicates_for(
            session, run.base, run.changed, root=run.root, start=run.start
        )
        extra.extend(found)
        notices.extend(notice)
        run.duplicates_unfinished |= DUPLICATES_SKIPPED in notice
    return extra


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
def _prioritised(work: Sequence[_Work], root: Path, carried: frozenset[str]) -> list[_Work]:
    # Why: files differing from HEAD (staged, unstaged, untracked) are this turn's edits.
    changed, _ = changed_since_base(root, BaseRef("HEAD", "head"), resolved=True)
    dirty = frozenset(_rel_to(root, path) for path in changed or ())
    # Tiers: dirty and left over, dirty, left over only, the rest; each ordered by path.
    return sorted(
        work,
        key=lambda entry: ((entry.rel not in dirty) * 2 + (entry.rel not in carried), entry.rel),
    )


# [L1] Judge One Work Item, Or Leave It Unchecked Once The Stop's Deadline Has Passed
def _judge_one(work_entry: _Work, run: _Run) -> None:
    if _over_total(run.start):  # Why: before any per-file work, so a backlog costs nothing
        run.unchecked.append(work_entry.rel)
        return
    if work_entry.parsed is None or work_entry.session is None:
        _judge_unscanned(work_entry.path, work_entry.rel, run)
        return
    target = Path(work_entry.parsed.abs_path_str)
    basis = basis_for(target, work_entry.session.config, run.base)
    run.note_order(basis)  # before the cache: a cached outcome still has this basis
    key = run.key(
        work_entry.rel,
        work_entry.parsed.raw_source,
        (basis.current, basis.baseline, work_entry.session.config),
    )
    if run.hit(work_entry.rel, key):
        return
    judged = judge_target(target, work_entry.parsed, basis)
    run.add(
        work_entry.rel,
        key,
        outcome_of(work_entry.parsed, work_entry.session.config, judged, run.base),
    )


# [L3] The Over-Budget Lines: Block Text On A First Stop, A Pass-With-Notice Under The Loop Guard
def _incomplete_lines(run: _Run, *, report_only: bool) -> list[str]:
    lines = [] if report_only or not run.duplicates_unfinished else [DUPLICATES_BLOCK]
    paths = run.unchecked
    if not paths:
        return lines
    listed = list(paths[:UNCHECKED_LISTED])
    more = len(paths) - len(listed)
    names = ", ".join(listed) + (f", and {more} more" if more > 0 else "")
    check = f"run `topdown check {' '.join(listed)}`" + (" for the first few" if more > 0 else "")
    if report_only:
        return [UNCHECKED_PASSED.format(count=len(paths), names=names, check=check)]
    block = [UNCHECKED_BLOCK.format(count=len(paths)), f"  not checked: {names}; {check}."]
    return [*lines, *block]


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


# [L2] Cross-File Duplicates Of The Changed Files: Partners From The Cache Index, Never Silent
def _duplicates_for(
    session: runner.ScanSession,
    base: BaseRef,
    changed: frozenset[Path],
    *,
    root: Path,
    start: float,
) -> tuple[tuple[Violation, ...], tuple[str, ...]]:
    left = STOP_TOTAL_BUDGET_S - (monotonic() - start)  # Why: never past the one stop deadline
    deadline = Deadline(monotonic(), max(0.0, min(STOP_BUDGET_S, left)))
    if expired(deadline, monotonic()) or _over_total(start):
        return (), (DUPLICATES_SKIPPED,)  # no point hashing every unchanged file
    unchanged = [path for path in session.targets.files if path.resolve() not in changed]
    approved = base_config_for(session.config_root, base, session.config).config
    key = duplicates_key(root, session, changed=changed, approved=approved, base=base)
    group = runner.relative_posix(session.config_root, root)
    hit = None if key is None else load_duplicates(root, group, key)
    if hit is not None:
        return hit, ()  # Why: every file, config and the base are as when this was computed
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
    if _over_total(start):
        return (), (DUPLICATES_SKIPPED,)
    both = (*session.parsed, *partners)
    found = _stricter_duplicates(both, session, base, changed, approved=approved)
    if key is not None:
        save_duplicates(root, group, key, found)
    return found, ()


# [L3] The Partner Files Parsed (Those Whose Root-Relative Path Is Wanted)
def _parse_partners(
    paths: Sequence[Path], wanted: frozenset[str], config_root: Path
) -> tuple[ParsedFile, ...] | None:
    parsed: list[ParsedFile] = []
    grammars = probe_grammar_facts()  # Why: probing reads package metadata, so once for all
    for path in paths:
        rel = runner.relative_posix(path, config_root)
        if rel not in wanted:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None  # a partner vanished after the index read: the pass is incomplete
        parsed.append(build_parsed_file(text, rel, str(path.resolve()), grammars))
    return tuple(parsed)


# [L3] Duplicate Findings Under The Stricter Of The On-Disk And The Approved Config (R7)
def _stricter_duplicates(
    parsed_files: Sequence[ParsedFile],
    session: runner.ScanSession,
    base: BaseRef,
    changed: frozenset[Path],
    *,
    approved: TopdownConfig,
) -> tuple[Violation, ...]:
    current = fresh_duplicates(parsed_files, session.config, base.ref, changed)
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
    basis = basis_for(path, config, run.base)
    ungoverned = config_path is None
    if (ungoverned and basis.origin not in APPROVED_ORIGINS) or is_excluded_under(basis):
        return  # no config on disk or at the base governs it, or both exclude it
    text = path.read_text(encoding="utf-8", errors="replace")
    blob = head_blob(path, run.base.ref)
    at_base = blob.status == "tracked" and is_generated_source(blob.text, path.name)
    if at_base and is_generated_source(text, path.name):
        return
    key = run.key(rel, text, (basis.current, basis.baseline, config))
    if run.hit(rel, key):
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
