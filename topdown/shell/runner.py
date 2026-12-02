"""Shell runner: reads each file once, builds ParsedFile IR, and drives the pure rule registry."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_overrides import config_for_path
from topdown.core.graph.local_imports import build_resolver_context
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.parser_loader import GrammarFacts
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules.canon02_layers import layer_import_outcome
from topdown.core.rules.llm08_crossfile import CrossFileOutcome, duplicate_function_outcome
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.core.specs import SVELTE_PARTIAL_SCOPE, is_svelte_path
from topdown.shell.discovery import (
    SKIP_DIRS,
    ScanTargets,
    collect_supported_files,
    filter_targets_to_changed,
)
from topdown.shell.git import collect_git_churn, resolve_changed_paths
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.workspace import discover_workspace
from topdown.shell.workspace_config import read_config_file

CONFIG_FILENAME = "topdown.toml"
CHANGED_PATHS_FAILED = "Failed to resolve git changed paths."
UNREADABLE_SOURCE = "{path}: unreadable source file."
CONFIG_NOT_FOUND = "Config file not found: {path}"
ROOTS_WARNING = (
    "topdown: warning: targets resolve to different topdown.toml roots; "
    "using the first path's root ({root}) for every target."
)
# Per start directory: (nearest topdown.toml or None, its config, its load error)
DirConfigs = dict[Path, tuple[Path | None, TopdownConfig, str | None]]
__all__ = [
    "CONFIG_FILENAME",
    "SKIP_DIRS",
    "ScanSession",
    "collect_git_churn",
    "evaluate_session",
    "find_config_path",
    "load_effective_config",
    "relative_posix",
    "scan_grouped",
    "scan_paths",
]


@dataclass(frozen=True)
class ScanSession:
    """One governing config's scan: config, its targets, and the cached ParsedFile batch.

    Run-wide discovery tallies (excluded and unsupported counts) are carried by the first session
    of a grouped scan, so summing the sessions' coverage counts each of them once.
    """

    config: TopdownConfig
    config_root: Path
    targets: ScanTargets
    parsed: tuple[ParsedFile, ...]
    changed_ref: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def parse_errors(self) -> tuple[str, ...]:
        errors: list[str] = []
        for parsed in self.parsed:
            errors.extend(parsed.parse_errors)
        return tuple(errors)


# [L0] Scan Every Target Through One Config: The --config File, Else The First Path's Nearest
def scan_paths(
    raw_paths: Sequence[str],
    *,
    config_path: Path | None = None,
    changed_ref: str | None = None,
) -> tuple[ScanSession | None, str | None]:
    first = Path(raw_paths[0]) if raw_paths else Path(".")
    if not first.exists():
        return None, f"Path not found: {first}"
    sessions, error = _scan_one_root(raw_paths, first, config_path, changed_ref)
    return (sessions[0] if sessions else None), error


# [L0] Discover Every Target And Scan Each Nearest-Config Group Once (One Config When Forced)
def scan_grouped(
    raw_paths: Sequence[str],
    *,
    config_path: Path | None = None,
    changed_ref: str | None = None,
    single_root: bool = False,
    parse_only: frozenset[Path] | None = None,
) -> tuple[tuple[ScanSession, ...], str | None]:
    first = Path(raw_paths[0]) if raw_paths else Path(".")
    if not first.exists():
        return (), f"Path not found: {first}"
    if config_path is not None or single_root:
        return _scan_one_root(raw_paths, first, config_path, changed_ref, parse_only=parse_only)
    return _scan_nearest(raw_paths, first, changed_ref, parse_only)


# [L1] One Config Governs Every Target: The --config File, Else The First Path's Nearest
def _scan_one_root(
    raw_paths: Sequence[str],
    first: Path,
    config_path: Path | None,
    changed_ref: str | None,
    *,
    parse_only: frozenset[Path] | None = None,
) -> tuple[tuple[ScanSession, ...], str | None]:
    config, config_error = load_effective_config(_start_dir_for(first), config_path)
    if config_error is not None:
        return (), config_error
    config_root = Path(config.root_posix)
    excludes = partial(_config_excludes, root=config_root, exclude_dirs=config.exclude_dirs)
    targets, target_error = collect_supported_files(raw_paths, is_excluded=excludes)
    if target_error is not None:
        return (), target_error
    targets, changed_error = _apply_changed_filter(targets, first, changed_ref)
    if changed_error is not None:
        return (), changed_error
    facts = probe_grammar_facts()
    parsed = tuple(
        _parse_file(path, config_root, facts) for path in _to_parse(targets.files, parse_only)
    )
    warnings = (*_root_warnings(raw_paths, config_root, config_path), *config.notices)
    session = ScanSession(config, config_root, targets, parsed, changed_ref, warnings)
    return (session,), None


# [L1] Each File's Nearest topdown.toml Governs It (CWD Default When None); One Session Per Group
def _scan_nearest(
    raw_paths: Sequence[str],
    first: Path,
    changed_ref: str | None,
    parse_only: frozenset[Path] | None = None,
) -> tuple[tuple[ScanSession, ...], str | None]:
    cache: DirConfigs = {}
    targets, target_error = collect_supported_files(
        raw_paths, is_excluded=partial(_excluded_by_nearest, cache=cache)
    )
    if target_error is not None:
        return (), target_error
    targets, changed_error = _apply_changed_filter(targets, first, changed_ref)
    if changed_error is not None:
        return (), changed_error
    facts = probe_grammar_facts()
    sessions: list[ScanSession] = []
    for position, files in enumerate(_group_by_config(targets.files, first)):
        _key, config, config_error = _governing(files[0] if files else first, cache)
        if config_error is not None:
            return (), config_error
        config_root = Path(config.root_posix)
        group = _group_targets(targets, files, carries_run_tallies=position == 0)
        parsed = tuple(
            _parse_file(path, config_root, facts) for path in _to_parse(files, parse_only)
        )
        sessions.append(
            ScanSession(config, config_root, group, parsed, changed_ref, config.notices)
        )
    return tuple(sessions), None


# [L3] The Files To Parse: All Of Them, Or Only Those Whose Resolved Path Is In `parse_only`
def _to_parse(files: Sequence[Path], parse_only: frozenset[Path] | None) -> tuple[Path, ...]:
    if parse_only is None:
        return tuple(files)
    return tuple(path for path in files if path.resolve() in parse_only)


# [L0] Discovery Predicate: True When The File's Nearest topdown.toml Excludes It
def _excluded_by_nearest(path: Path, *, cache: DirConfigs) -> bool:
    _key, config, _error = _governing(path, cache)
    return _config_excludes(path, root=Path(config.root_posix), exclude_dirs=config.exclude_dirs)


# [L2] Files Grouped By Their Nearest topdown.toml (None For No Ancestor), In First-Seen Order
def _group_by_config(files: Sequence[Path], fallback: Path) -> list[tuple[Path, ...]]:
    keys_by_dir: dict[Path, Path | None] = {}
    grouped: dict[Path | None, list[Path]] = {}
    for path in files:
        start = _start_dir_for(path)
        if start not in keys_by_dir:
            keys_by_dir[start] = find_config_path(start)
        grouped.setdefault(keys_by_dir[start], []).append(path)
    if not grouped:
        grouped[find_config_path(_start_dir_for(fallback))] = []
    return [tuple(members) for members in grouped.values()]


# [L2] Nearest topdown.toml Governing One File (Its Config And Load Error), Cached Per Directory
def _governing(path: Path, cache: DirConfigs) -> tuple[Path | None, TopdownConfig, str | None]:
    start = _start_dir_for(path)
    if start not in cache:
        key = find_config_path(start)
        config, error = read_config_file(key) if key is not None else _cwd_default()
        cache[start] = (key, config, error)
    return cache[start]


# [L3] Apply The --changed Filter When A Ref Was Requested
def _apply_changed_filter(
    targets: ScanTargets, first: Path, changed_ref: str | None
) -> tuple[ScanTargets, str | None]:
    if changed_ref is None:
        return targets, None
    changed, error = resolve_changed_paths(first.resolve(), changed_ref)
    if error is not None or changed is None:
        return targets, error or CHANGED_PATHS_FAILED
    return filter_targets_to_changed(targets, changed), None


# [L2] Read One File Once And Build Its ParsedFile
def _parse_file(path: Path, config_root: Path, facts: Mapping[str, GrammarFacts]) -> ParsedFile:
    rel_posix = relative_posix(path, config_root)
    source = _read_source(path)
    if source is None:
        abs_path = str(path.resolve())
        return ParsedFile(rel_posix, abs_path, "", (), (UNREADABLE_SOURCE.format(path=rel_posix),))
    return build_parsed_file(source, rel_posix, str(path.resolve()), facts)


# [L3] One Group's ScanTargets; Run-Wide Discovery Tallies Are Carried Only By The First Group
def _group_targets(
    run: ScanTargets, files: tuple[Path, ...], *, carries_run_tallies: bool
) -> ScanTargets:
    partial_count = sum(1 for path in files if is_svelte_path(path.as_posix()))
    tallies = run if carries_run_tallies else ScanTargets(files=())
    return ScanTargets(
        files=files,
        partial_files=partial_count,
        partial_scopes=(SVELTE_PARTIAL_SCOPE,) if partial_count > 0 else (),
        excluded_count=tallies.excluded_count,
        unsupported_files=tallies.unsupported_files,
        unsupported_extensions=tallies.unsupported_extensions,
    )


# [L3] True When A File Under The Governing Root Falls Under One Of That Config's exclude_dirs
def _config_excludes(path: Path, *, root: Path, exclude_dirs: tuple[str, ...]) -> bool:
    if not exclude_dirs:
        return False
    try:
        rel_posix = path.resolve().relative_to(root).as_posix()
    except ValueError:
        return False
    return any(rel_posix == prefix or rel_posix.startswith(f"{prefix}/") for prefix in exclude_dirs)


# [L0] Run The Rule Registry Over Every Cached ParsedFile, Each Under Its Path's Effective Config
def evaluate_session(session: ScanSession) -> tuple[Violation, ...]:
    found: list[Violation] = []
    for parsed in session.parsed:
        config = config_for_path(session.config, parsed.rel_posix_path)
        found.extend(evaluate_parsed_file(parsed, config))
    outcome = duplicate_function_outcome(session.parsed, session.config)
    layers = _layer_outcome(session)
    consumed = outcome.consumed_waivers | layers.consumed_waivers
    return (
        *_without_consumed_stale(found, consumed),
        *outcome.violations,
        *layers.violations,
    )


# [L2] Layer-Import Findings; The Workspace Is Read From Disk Only When Layers Or Forbid Are Written
def _layer_outcome(session: ScanSession) -> CrossFileOutcome:
    boundaries = session.config.boundaries
    if not (boundaries.layers or boundaries.forbid):
        return CrossFileOutcome((), frozenset())
    workspace = discover_workspace(session.parsed, session.config_root)
    context = build_resolver_context(
        session.parsed,
        workspace.go_modules,
        workspace.rust_crates,
        python_roots=workspace.python_roots,
    )
    return layer_import_outcome(session.parsed, session.config, context)


# [L3] Drop Stale-Waiver Findings For Directives A Cross-File Finding Consumed
def _without_consumed_stale(
    found: Sequence[Violation], consumed: frozenset[tuple[str, int]]
) -> list[Violation]:
    return [
        entry
        for entry in found
        if not (entry.category == "stale-waiver" and (entry.path, entry.line) in consumed)
    ]


# [L2] Load topdown.toml (Explicit Path Or Nearest Ancestor); root_posix Is The Governing Root
def load_effective_config(
    start_dir: Path, explicit_config: Path | None
) -> tuple[TopdownConfig, str | None]:
    start = start_dir.resolve()
    if explicit_config is not None and not explicit_config.is_file():
        return TopdownConfig(root_posix=start.as_posix()), CONFIG_NOT_FOUND.format(
            path=explicit_config
        )
    config_path = explicit_config if explicit_config is not None else find_config_path(start)
    if config_path is None:
        return _cwd_default()
    return read_config_file(config_path)


# [L3] Built-In Defaults Rooted At The CWD, For Files No topdown.toml Governs
def _cwd_default() -> tuple[TopdownConfig, str | None]:
    return load_config_from_toml(None, Path.cwd().resolve().as_posix())


# [L2] Warn On Different topdown.toml Roots (Single-Root Modes Only; Grouped Scans Do Not)
def _root_warnings(
    raw_paths: Sequence[str], config_root: Path, explicit_config: Path | None
) -> tuple[str, ...]:
    if explicit_config is not None:
        return ()
    roots: set[str] = set()
    for raw in raw_paths:
        found = find_config_path(_start_dir_for(Path(raw))) if Path(raw).exists() else None
        roots.add(found.parent.as_posix() if found is not None else "")
    if len(roots) < 2:
        return ()
    return (ROOTS_WARNING.format(root=config_root.as_posix()),)


# [L3] Nearest topdown.toml At Or Above A Directory
def find_config_path(start_dir: Path) -> Path | None:
    current = start_dir.resolve()
    for folder in (current, *current.parents):
        candidate = folder / CONFIG_FILENAME
        if candidate.is_file():
            return candidate
    return None


# [L3] Directory From Which Config Discovery Starts
def _start_dir_for(first: Path) -> Path:
    resolved = first.resolve()
    return resolved if resolved.is_dir() else resolved.parent


# [L3] Root-Relative POSIX Path; Outside The Root It Is Relative With `..` (Absolute Off-Drive)
def relative_posix(path: Path, config_root: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(config_root).as_posix()
    except ValueError:
        pass
    try:
        return Path(os.path.relpath(resolved, config_root)).as_posix()
    except ValueError:
        return resolved.as_posix()


# [L3] UTF-8 Text Of A File Or None When It Cannot Be Read
def _read_source(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
