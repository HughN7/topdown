"""Shell runner: reads each file once, builds ParsedFile IR, and drives the pure rule registry."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.parser_loader import GrammarFacts
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell.discovery import (
    SKIP_DIRS,
    ScanTargets,
    collect_supported_files,
    filter_targets_to_changed,
)
from topdown.shell.git import collect_git_churn, resolve_changed_paths
from topdown.shell.grammar_probe import probe_grammar_facts

CONFIG_FILENAME = "topdown.toml"
__all__ = [
    "CONFIG_FILENAME",
    "SKIP_DIRS",
    "ScanSession",
    "collect_git_churn",
    "evaluate_session",
    "find_config_path",
    "load_effective_config",
    "relative_posix",
    "scan_paths",
]


@dataclass(frozen=True)
class ScanSession:
    """Everything one scan read: config, discovered targets, and the cached ParsedFile batch."""

    config: TopdownConfig
    config_root: Path
    targets: ScanTargets
    parsed: tuple[ParsedFile, ...]
    changed_ref: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def parse_errors(self) -> tuple[str, ...]:
        return tuple(error for parsed in self.parsed for error in parsed.parse_errors)


# [L0] Discover, Read Once, And Parse Every Target Into The IR
def scan_paths(
    raw_paths: Sequence[str],
    *,
    config_path: Path | None = None,
    changed_ref: str | None = None,
) -> tuple[ScanSession | None, str | None]:
    first = Path(raw_paths[0]) if raw_paths else Path(".")
    if not first.exists():
        return None, f"Path not found: {first}"
    config, config_error = load_effective_config(_start_dir_for(first), config_path)
    if config_error is not None:
        return None, config_error
    config_root = Path(config.root_posix)
    targets, target_error = collect_supported_files(
        raw_paths, exclude_dirs=config.exclude_dirs, exclude_root=config_root
    )
    if target_error is not None:
        return None, target_error
    targets, changed_error = _apply_changed_filter(targets, first, changed_ref)
    if changed_error is not None:
        return None, changed_error
    facts = probe_grammar_facts()
    parsed = tuple(_parse_file(path, config_root, facts) for path in targets.files)
    warnings = (*_root_warnings(raw_paths, config_root, config_path), *config.notices)
    return ScanSession(config, config_root, targets, parsed, changed_ref, warnings), None


# [L3] Run The Rule Registry Over Every Cached ParsedFile
def evaluate_session(session: ScanSession) -> tuple[Violation, ...]:
    found: list[Violation] = []
    for parsed in session.parsed:
        found.extend(evaluate_parsed_file(parsed, session.config))
    return tuple(found)


# [L1] Load topdown.toml (Explicit Path Or Nearest Ancestor); root_posix Is The Governing Root
def load_effective_config(
    start_dir: Path, explicit_config: Path | None
) -> tuple[TopdownConfig, str | None]:
    start = start_dir.resolve()
    if explicit_config is not None and not explicit_config.is_file():
        return TopdownConfig(
            root_posix=start.as_posix()
        ), f"Config file not found: {explicit_config}"
    config_path = explicit_config if explicit_config is not None else find_config_path(start)
    if config_path is None:
        return load_config_from_toml(None, Path.cwd().resolve().as_posix())
    root_posix = config_path.resolve().parent.as_posix()
    try:
        text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return TopdownConfig(root_posix=root_posix), f"Invalid config {config_path}: {exc}"
    return load_config_from_toml(text, root_posix)


# [L2] Warn When Targets Resolve To Different topdown.toml Roots (Only The First Path Governs)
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
    return (
        "topdown: warning: targets resolve to different topdown.toml roots; "
        f"using the first path's root ({config_root.as_posix()}) for every target.",
    )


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


# [L3] Apply The --changed Filter When A Ref Was Requested
def _apply_changed_filter(
    targets: ScanTargets, first: Path, changed_ref: str | None
) -> tuple[ScanTargets, str | None]:
    if changed_ref is None:
        return targets, None
    changed, error = resolve_changed_paths(first.resolve(), changed_ref)
    if error is not None or changed is None:
        return targets, error or "Failed to resolve git changed paths."
    return filter_targets_to_changed(targets, changed), None


# [L1] Read One File Once And Build Its ParsedFile
def _parse_file(path: Path, config_root: Path, facts: Mapping[str, GrammarFacts]) -> ParsedFile:
    rel_posix = relative_posix(path, config_root)
    source = _read_source(path)
    if source is None:
        abs_path = str(path.resolve())
        return ParsedFile(rel_posix, abs_path, "", (), (f"{rel_posix}: unreadable source file.",))
    return build_parsed_file(source, rel_posix, str(path.resolve()), facts)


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
