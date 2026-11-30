"""Stop-check judging: changed files against the base, under the stricter config (R5, R6, R7)."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from topdown.core.balance_trade import trade_line
from topdown.core.config import TopdownConfig, load_config_from_toml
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
from topdown.shell.hook import APPROVED_ORIGINS, is_hookable_file
from topdown.shell.hook_basis import basis_for, is_excluded, is_excluded_under
from topdown.shell.hook_judge import JudgedFile, judge_target


class StopJudgement(NamedTuple):
    verdict: HookVerdict
    pending: tuple[tuple[str, int, str], ...]
    trade: str
    files: int
    config_errors: tuple[str, ...] = ()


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
    errors = config_errors(root)
    by_resolved = {path.resolve(): path for path in sources}  # governance follows the repo path
    scanned: set[Path] = set()
    for session in sessions:
        mine = tuple(
            item
            for item in session.parsed
            if _resolved(item) in by_resolved
            and _config_for(by_resolved[_resolved(item)]) is not None
        )
        scanned.update(_resolved(item) for item in mine)
        for item in mine:
            target = Path(item.abs_path_str)
            result = judge_target(target, item, basis_for(target, session.config))
            judged.append(_Judged(item, session.config, result))
        if mine:
            extra.extend(
                fresh_duplicates(session.parsed, session.config, base.ref, frozenset(by_resolved))
            )
    for path in sorted(path for key, path in by_resolved.items() if key not in scanned):
        found, reason = _judge_unscanned(path, base, root)
        if reason is not None:
            errors.append(reason)
        judged.extend(found)
    folded = _fold(judged, extra, base)
    return folded._replace(config_errors=tuple(dict.fromkeys(errors))), None


# [L1] Every topdown.toml Under The Root That Fails To Load, As A Message (Excluded Dirs Skipped)
def config_errors(root: Path) -> list[str]:
    top = root.resolve()
    errors: list[str] = []
    governing: dict[str, TopdownConfig | None] = {}
    for current, names, files in os.walk(top):
        here = Path(current)
        config = governing.get(current)
        if runner.CONFIG_FILENAME in files:
            config = _loaded_or_error(here, top, config, errors)
        names[:] = [name for name in names if _walkable(here / name, config)]
        governing.update({os.path.join(current, name): config for name in names})
    return errors


# [L2] The Config At A Directory When It Loads; Else The Inherited One, With Its Error Recorded
def _loaded_or_error(
    here: Path, top: Path, inherited: TopdownConfig | None, errors: list[str]
) -> TopdownConfig | None:
    path = here / runner.CONFIG_FILENAME
    loaded, error = runner.load_effective_config(here, path)
    if error is None:
        return loaded
    errors.append(f"{_rel(path, top)}: {error}")
    return inherited


# [L3] A Directory The Config Walk Enters: Not Skipped, Not .git, Not Excluded
def _walkable(folder: Path, config: TopdownConfig | None) -> bool:
    if folder.name == ".git" or is_skipped_dir_name(folder.name):
        return False
    if config is None:
        return True
    return not is_excluded(runner.relative_posix(folder, Path(config.root_posix)), config)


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
        return [], f"{_rel(config_path or path.parent, root.resolve())}: {error}"
    basis = basis_for(path, config)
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


# [L3] A Path Relative To The Git Root, In POSIX Form
def _rel(path: Path, root: Path) -> str:
    return runner.relative_posix(path, root)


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
