"""`topdown audit --since <commit> [--json] [PATH]`: re-judge everything since a commit, fresh.

Read-only: it never writes the repository, `.topdown/`, a ref, the event log or any cache, and it
never reads the stop, skeleton or verdict caches or the stop state. It reads the event log only to
find a git-ignored file edited after the commit despite an older modification time, which can add
an exit 2 and never remove one. Exit 0 is clean; 2 means blocks, moves, or that the audit could
not run or could not judge something.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from topdown.core.audit.blocks import block_counts, new_blocks
from topdown.core.audit.models import AuditReport, NotCovered, audit_exit_code
from topdown.core.audit.render import render_json, render_text
from topdown.core.config import TopdownConfig
from topdown.shell.audit_git import AuditReadError, audit_file_set, read_at_since, resolve_since
from topdown.shell.audit_judge import judge_parsed, parse_texts, partial_parse_entries
from topdown.shell.audit_moves_run import MoveInputs, collect_moves
from topdown.shell.audit_scope import (
    age_loose_files,
    classify_files,
    layer_limit_notes,
    pre_existing_block_notes,
    read_disk_text,
    without_pre_existing_generated,
)
from topdown.shell.base_config import config_from_texts
from topdown.shell.git import git_root_of, probe_dir_of
from topdown.shell.git_deadline import clear_git_stall, git_stall_text, git_stalled
from topdown.shell.tier_tag_notice import tier_tag_removed_notice
from topdown.shell.workspace_config import CONFIG_FILENAME

EXIT_ERROR = 2


# [entry] Run The Audit And Return Its Exit Code (0 Clean, 2 Blocks, Moves, Or Errors)
def run_audit(since: str, path: Path, as_json: bool) -> int:
    clear_git_stall()
    root = git_root_of(probe_dir_of(path))
    if root is None and git_stalled():
        print(f"topdown audit: could not start: {git_stall_text()}", file=sys.stderr)
        return EXIT_ERROR
    if root is None:
        print("topdown audit: not inside a git repository", file=sys.stderr)
        return EXIT_ERROR
    resolved = resolve_since(root, since)
    if resolved.commit is None:
        print(f"topdown audit: {resolved.error}", file=sys.stderr)
        return EXIT_ERROR
    report = build_report(root, resolved.commit)
    if not as_json:
        notice = tier_tag_removed_notice(root)
        if notice:
            print(notice, file=sys.stderr)
    print(json.dumps(render_json(report), indent=2) if as_json else render_text(report))
    return audit_exit_code(report)


# [entry] The Whole Report: Fresh Blocks Not Present At Since, Moves, And What No Check Covered
def build_report(root: Path, since: str) -> AuditReport:
    read_gaps: list[NotCovered] = []
    approved = _config_text(_text_at_since(root, since, CONFIG_FILENAME, read_gaps), root)
    disk = _config_text(_disk_config_text(root, read_gaps), root)
    configs = (approved or _defaults(root), disk or _defaults(root))
    files = audit_file_set(root, since)
    aging = age_loose_files(root, files, since)
    scope = without_pre_existing_generated(classify_files(root, files, configs), aging.pre_existing)
    after = parse_texts(root, scope.texts)
    then = _texts_at_since(root, since, scope.texts, aging.pre_existing, gaps=read_gaps)
    before = parse_texts(root, {rel: text for rel, text in then.items() if text is not None})
    judged_now = judge_parsed(root, after, configs)
    blocks, preexisting = new_blocks(judged_now, judge_parsed(root, before, configs))
    inputs = MoveInputs(
        root, since, approved, disk, before, after, scope, (*files.changed, *files.untracked)
    )
    moved = collect_moves(inputs)
    gaps = (
        *read_gaps,
        *scope.not_covered,
        *aging.not_covered,
        *pre_existing_block_notes(aging.pre_existing, block_counts(judged_now)),
        *layer_limit_notes(configs),
        *moved.not_covered,
        *partial_parse_entries(after),
    )
    # Why: a failure can be reached by two checks (config, generated files); each line says it once.
    named = tuple(dict.fromkeys(gaps))
    return AuditReport(since, blocks, preexisting, moved.moves, named, len(scope.texts))


# Each Judged File's Text At Since: Its Current Text When It Predates The Commit, Else The Blob
def _texts_at_since(
    root: Path,
    since: str,
    texts: dict[str, str],
    pre_existing: frozenset[str],
    *,
    gaps: list[NotCovered],
) -> dict[str, str | None]:
    return {
        rel: text if rel in pre_existing else _text_at_since(root, since, rel, gaps)
        for rel, text in texts.items()
    }


# The Text Of `rel` At Since: None When Absent; A Failed Read Is Named Once And Reads As None
def _text_at_since(root: Path, since: str, rel: str, gaps: list[NotCovered]) -> str | None:
    try:
        return read_at_since(root, since, rel)
    except AuditReadError as error:
        gaps.append(NotCovered(rel, str(error)))
        return None


# A Root Config Text As A Config, None When There Is No Text Or It Does Not Parse
def _config_text(text: str | None, root: Path) -> TopdownConfig | None:
    if text is None:
        return None
    return config_from_texts(root, root, {CONFIG_FILENAME: text})


# The Root Config's Text On Disk: None When Absent; A Failed Read Is Named Once, Then None
def _disk_config_text(root: Path, gaps: list[NotCovered]) -> str | None:
    try:
        return read_disk_text(root / CONFIG_FILENAME, CONFIG_FILENAME)
    except AuditReadError as error:
        gaps.append(NotCovered(CONFIG_FILENAME, str(error)))
        return None


# Built-In Defaults For A Repository With No Config
def _defaults(root: Path) -> TopdownConfig:
    return TopdownConfig(root_posix=root.as_posix())
