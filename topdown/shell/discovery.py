"""Scan target discovery: supported-file collection, SKIP_DIRS, and config exclusion (I/O shell)."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from topdown.core.generated import HEADER_READ_LIMIT, is_generated_source
from topdown.core.specs import SVELTE_PARTIAL_SCOPE, is_svelte_path, spec_for_path

SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "target",
        "__pycache__",
        "dist",
        "build",
        ".build",
        ".svelte-kit",
        ".next",
        ".claude",
        ".cursor",
        ".codex",
    }
)
# Directory-name suffixes of documentation bundles whose sources are snippets, not project code
SKIP_DIR_SUFFIXES: tuple[str, ...] = (".docc",)


@dataclass(frozen=True)
class ScanTargets:
    files: tuple[Path, ...]
    partial_files: int = 0
    partial_scopes: tuple[str, ...] = ()
    excluded_count: int = 0
    unsupported_files: int = 0
    unsupported_extensions: tuple[str, ...] = ()


@dataclass
class _Tally:
    files: list[Path] = field(default_factory=list)
    seen: set[Path] = field(default_factory=set)
    named: frozenset[Path] = frozenset()
    partial: int = 0
    excluded: int = 0
    unsupported: int = 0
    extensions: set[str] = field(default_factory=set)


# [L0] Collect Supported Source Files Under The Given Paths
def collect_supported_files(
    raw_paths: Sequence[str],
    *,
    is_excluded: Callable[[Path], bool] | None = None,
) -> tuple[ScanTargets, str | None]:
    problem = _argument_problem(raw_paths)
    if problem is not None:
        return ScanTargets(files=()), problem
    # A named file wins over any directory walk that reaches the same real file
    candidates = [Path(raw_entry) for raw_entry in raw_paths]
    named = frozenset(candidate.resolve() for candidate in candidates if not candidate.is_dir())
    tally = _Tally(named=named)
    for raw_entry in raw_paths:
        target = Path(raw_entry)
        if target.is_dir():
            _scan_directory(target, is_excluded, tally=tally)
        else:
            _add_explicit(tally, target)
    targets = _targets_from(tally)
    if not targets.files:
        return targets, _empty_scan_message(raw_paths, targets)
    return targets, None


# [L1] First Bad Argument In Order (Missing Path, Or Unsupported Named File), Else None
def _argument_problem(raw_paths: Sequence[str]) -> str | None:
    for raw_entry in raw_paths:
        target = Path(raw_entry)
        if not target.exists():
            return f"Path not found: {raw_entry}"
        if not target.is_dir() and not is_supported_target(target):
            return (
                f"Unsupported input file '{raw_entry}' "
                f"(extension '{describe_file_extension(target)}')."
            )
    return None


# [L3] Keep Only Targets Present In The Changed-Path Set
def filter_targets_to_changed(targets: ScanTargets, changed_paths: frozenset[Path]) -> ScanTargets:
    normalized = frozenset(entry.resolve() for entry in changed_paths)
    kept = tuple(
        file_path
        for file_path in targets.files
        if file_path in changed_paths or file_path.resolve() in normalized
    )
    partial = sum(1 for file_path in kept if is_svelte_path(file_path.as_posix()))
    return ScanTargets(
        files=kept,
        partial_files=partial,
        partial_scopes=(SVELTE_PARTIAL_SCOPE,) if partial > 0 else (),
        excluded_count=targets.excluded_count,
        unsupported_files=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
    )


# [L1] Walk One Directory, Classifying Every File Once Per Real Path
def _scan_directory(
    target_dir: Path, is_excluded: Callable[[Path], bool] | None, *, tally: _Tally
) -> None:
    for path in sorted(_walk_regular_files(target_dir)):
        if not _claim_first_sighting(tally, path):
            continue
        if is_excluded is not None and is_excluded(path):
            tally.excluded += 1
        elif not is_supported_target(path):
            tally.unsupported += 1
            tally.extensions.add(describe_file_extension(path))
        elif _is_generated(path):
            tally.excluded += 1
        else:
            _add_supported(tally, path)


# [L2] Regular Files Under A Directory; Skipped Directories Are Pruned In Place Before Descending
def _walk_regular_files(target_dir: Path) -> list[Path]:
    found: list[Path] = []
    for dir_path, dir_names, file_names in os.walk(target_dir):
        dir_names[:] = [name for name in dir_names if not is_skipped_dir_name(name)]
        base = Path(dir_path)
        found.extend(
            base / name for name in file_names if name not in SKIP_DIRS and (base / name).is_file()
        )
    return found


# [L3] Whether A Directory Name Is Skipped: A SKIP_DIRS Name, Or A SKIP_DIR_SUFFIXES Bundle
def is_skipped_dir_name(name: str) -> bool:
    return name in SKIP_DIRS or name.lower().endswith(SKIP_DIR_SUFFIXES)


# [L3] Whether A Supported File Carries A Generated-Code Marker Or Generated Name
def _is_generated(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            head = handle.read(HEADER_READ_LIMIT).decode("utf-8-sig", errors="replace")
    except OSError:
        head = ""
    return is_generated_source(head, path.name)


# [L1] Record A Named Supported File Unless The Same Real File Was Already Named
def _add_explicit(tally: _Tally, path: Path) -> None:
    real_path = path.resolve()
    if real_path in tally.seen:
        return
    tally.seen.add(real_path)
    _add_supported(tally, path)


# [L3] Claim A Walked File On First Sighting; Repeats And Files A Named Path Covers Are Skipped
def _claim_first_sighting(tally: _Tally, path: Path) -> bool:
    real_path = path.resolve()
    if real_path in tally.seen or real_path in tally.named:
        return False
    tally.seen.add(real_path)
    return True


# [L3] Record A Supported File
def _add_supported(tally: _Tally, path: Path) -> None:
    tally.files.append(path)
    tally.partial += 1 if is_svelte_path(path.as_posix()) else 0


# [L3] Freeze A Tally Into ScanTargets
def _targets_from(tally: _Tally) -> ScanTargets:
    return ScanTargets(
        files=tuple(tally.files),
        partial_files=tally.partial,
        partial_scopes=(SVELTE_PARTIAL_SCOPE,) if tally.partial > 0 else (),
        excluded_count=tally.excluded,
        unsupported_files=tally.unsupported,
        unsupported_extensions=tuple(sorted(tally.extensions)),
    )


# [L3] Error Text When A Scan Finds Nothing To Check
def _empty_scan_message(raw_paths: Sequence[str], targets: ScanTargets) -> str:
    detail = (
        f" ({', '.join(targets.unsupported_extensions)})" if targets.unsupported_extensions else ""
    )
    return (
        f"0 supported source files found under {', '.join(raw_paths)}: "
        f"0 checked, {targets.excluded_count} excluded, "
        f"{targets.unsupported_files} unsupported{detail}."
    )


# [L3] Supported Languages Only; TypeScript Declaration Files Are Skipped
def is_supported_target(file_path: Path) -> bool:
    if file_path.name.lower().endswith(".d.ts"):
        return False
    posix = file_path.as_posix()
    return spec_for_path(posix) is not None or is_svelte_path(posix)


# [L3] Human Label For A File's Extension
def describe_file_extension(file_path: Path) -> str:
    if file_path.name.lower().endswith(".d.ts"):
        return ".d.ts"
    return file_path.suffix.lower() or "(no ext)"
