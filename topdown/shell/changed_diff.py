"""`check --changed`: keep only findings new since the ref, judged per changed file (spec 11.6)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.config_overrides import config_for_path
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.diff_findings import HookVerdict, unit_fingerprints
from topdown.core.report.head_compare import new_since_head, unit_changed
from topdown.core.rules.llm08_crossfile import CATEGORY as DUPLICATE_CATEGORY
from topdown.core.rules.llm08_crossfile import RULE as DUPLICATE_RULE
from topdown.core.rules.llm08_crossfile import duplicate_function_outcome
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell import runner
from topdown.shell.git import head_blob
from topdown.shell.hook_diff import HEAD_ERROR_NOTICE, SYNTAX_MARK, head_state, with_syntax_verdict


class ChangedOutcome(NamedTuple):
    """The findings new since the ref, how many were pre-existing, and what could not be checked."""

    violations: tuple[Violation, ...]
    preexisting: int
    notices: tuple[str, ...]
    syntax_blocked: bool
    partial: bool = False


class _FileJudgement(NamedTuple):
    kept: tuple[Violation, ...]
    preexisting: int
    notices: tuple[str, ...]


# [L0] One Group's Findings Reduced To Those New Since The Ref, Plus Syntax-Error Notices
def evaluate_changed(
    session: runner.ScanSession,
    ref: str,
    *,
    only: frozenset[Path] | None = None,
    syntax_blocks: bool = True,
) -> ChangedOutcome:
    """Judge every scanned file, or only the `only` paths (the full set still feeds LLM-08)."""
    found = runner.evaluate_session(session)
    paths = {parsed.rel_posix_path for parsed in session.parsed}
    kept: list[Violation] = [entry for entry in found if entry.path not in paths]
    notices: list[str] = []
    preexisting = 0
    syntax_blocked = False
    partial = False
    everything = frozenset(Path(item.abs_path_str).resolve() for item in session.parsed)
    scope = everything if only is None else only
    kept.extend(_fresh_cross_file(found, session.parsed, ref, scope, partners=only is not None))
    for parsed in session.parsed:
        if only is not None and Path(parsed.abs_path_str).resolve() not in only:
            continue
        own = tuple(entry for entry in found if entry.path == parsed.rel_posix_path)
        judged = _judge_file(session, parsed, own, ref)
        kept.extend(judged.kept)
        preexisting += judged.preexisting
        notices.extend(judged.notices)
        verdict = _syntax_verdict(parsed, ref, syntax_blocks)
        partial = partial or verdict.partial
        notices.extend(verdict.notices)
        syntax_blocked = syntax_blocked or verdict.syntax_blocked
    return ChangedOutcome(tuple(kept), preexisting, tuple(notices), syntax_blocked, partial)


# [L0] Cross-File Duplicates Among The Changed Files That Changed Against The Ref, Plus Partners
def fresh_duplicates(
    parsed_files: Sequence[ParsedFile],
    config: TopdownConfig,
    ref: str | None,
    only: frozenset[Path],
) -> tuple[Violation, ...]:
    found = duplicate_function_outcome(parsed_files, config).violations
    return tuple(_fresh_cross_file(found, parsed_files, ref, only, partners=True))


# [L1] The Cross-File Findings To Keep: Unit Changed On A Changed File, Or Naming One From Outside
def _fresh_cross_file(
    found: Sequence[Violation],
    parsed_files: Sequence[ParsedFile],
    ref: str | None,
    only: frozenset[Path],
    *,
    partners: bool,
) -> list[Violation]:
    cross = [entry for entry in found if _is_cross_file(entry)]
    kept = _duplicates_naming_changed(cross, parsed_files, only) if partners else []
    for parsed in parsed_files:
        if Path(parsed.abs_path_str).resolve() not in only:
            continue
        own = [entry for entry in cross if entry.path == parsed.rel_posix_path]
        if own:
            kept.extend(_changed_units(own, parsed, ref))
    return kept


# [L3] Evaluator Stand-In When Only The HEAD Unit Fingerprints Are Needed
def _no_findings(_parsed: ParsedFile) -> tuple[Violation, ...]:
    return ()


# [L2] One File's Cross-File Findings Whose Unit Differs From (Or Is Absent At) The Ref
def _changed_units(
    own: Sequence[Violation], parsed: ParsedFile, ref: str | None
) -> list[Violation]:
    blob = head_blob(Path(parsed.abs_path_str), ref)
    if blob.status == "error":
        return [replace(entry, level="warn") for entry in own]
    _, head_prints = head_state(blob, parsed, _no_findings)
    current_prints = unit_fingerprints(parsed)
    return [entry for entry in own if unit_changed(entry.symbol, current_prints, head_prints)]


# [L2] Duplicate Findings Landing On An Unchanged File That Name A Changed File As The Original
def _duplicates_naming_changed(
    found: Sequence[Violation], parsed_files: Sequence[ParsedFile], only: frozenset[Path]
) -> list[Violation]:
    changed: list[str] = []
    unchanged: set[str] = set()
    for parsed in parsed_files:
        if Path(parsed.abs_path_str).resolve() in only:
            changed.append(parsed.rel_posix_path)
        else:
            unchanged.add(parsed.rel_posix_path)
    kept: list[Violation] = []
    for entry in found:
        if entry.path not in unchanged:
            continue
        if any(f"{name}:" in entry.message for name in changed):
            kept.append(entry)
    return kept


# [L1] One File's Local Findings Compared With Its Version At The Ref
def _judge_file(
    session: runner.ScanSession, parsed: ParsedFile, own: Sequence[Violation], ref: str
) -> _FileJudgement:
    local = tuple(entry for entry in own if not _is_cross_file(entry))
    if not local:
        return _FileJudgement((), 0, ())
    blob = head_blob(Path(parsed.abs_path_str), ref)
    if blob.status == "error":
        notice = HEAD_ERROR_NOTICE.format(path=parsed.rel_posix_path)
        return _FileJudgement(tuple(replace(entry, level="warn") for entry in local), 0, (notice,))
    config = config_for_path(session.config, parsed.rel_posix_path)
    head_found, head_prints = head_state(blob, parsed, partial(evaluate_parsed_file, config=config))
    fresh = new_since_head(local, head_found, parsed=parsed, head_prints=head_prints)
    return _FileJudgement(fresh, len(local) - len(fresh), ())


# [L3] Workspace-Wide Findings The Per-File HEAD Evaluation Cannot Reproduce
def _is_cross_file(entry: Violation) -> bool:
    return entry.rule == DUPLICATE_RULE and entry.category == DUPLICATE_CATEGORY


# [L2] Syntax-Error Verdict For One File: Introduced Blocks, Pre-Existing Is A Partial Notice
def _syntax_verdict(parsed: ParsedFile, ref: str, blocks: bool) -> HookVerdict:
    empty = HookVerdict((), (), ())
    if not any(SYNTAX_MARK in note for note in parsed.parse_errors):
        return empty
    return with_syntax_verdict(empty, Path(parsed.abs_path_str), parsed, ref=ref, blocks=blocks)
