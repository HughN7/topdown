"""Scan target discovery: supported-file collection, SKIP_DIRS, and config exclusion (I/O shell)."""

from __future__ import annotations

import os
from collections.abc import Sequence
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
    partial: int = 0
    excluded: int = 0
    unsupported: int = 0
    extensions: set[str] = field(default_factory=set)


# [L0] Collect Supported Source Files Under The Given Paths
def collect_supported_files(
    raw_paths: Sequence[str],
    *,
    exclude_dirs: tuple[str, ...] = (),
    exclude_root: Path | None = None,
) -> tuple[ScanTargets, str | None]:
    tally = _Tally()
    for raw_entry in raw_paths:
        target = Path(raw_entry)
        if not target.exists():
            return ScanTargets(files=()), f"Path not found: {raw_entry}"
        if target.is_dir():
            _scan_directory(target, exclude_dirs, exclude_root, tally=tally)
        elif is_supported_target(target):
            _add_supported(tally, target)
        else:
            return ScanTargets(files=()), (
                f"Unsupported input file '{raw_entry}' "
                f"(extension '{describe_file_extension(target)}')."
            )
    targets = _targets_from(tally)
    if not targets.files:
        return targets, _empty_scan_message(raw_paths, targets)
    return targets, None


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


# [L1] Walk One Directory, Classifying Every File
def _scan_directory(
    target_dir: Path, exclude_dirs: tuple[str, ...], exclude_root: Path | None, *, tally: _Tally
) -> None:
    for path in sorted(_walk_regular_files(target_dir)):
        if _is_config_excluded(path, target_dir, exclude_dirs, exclude_root=exclude_root):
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


# [L3] True When A File Falls Under A Configured exclude_dirs Prefix
def _is_config_excluded(
    file_path: Path, target_root: Path, exclude_dirs: tuple[str, ...], *, exclude_root: Path | None
) -> bool:
    if not exclude_dirs:
        return False
    base = exclude_root if exclude_root is not None else target_root.resolve()
    try:
        rel_posix = file_path.resolve().relative_to(base).as_posix()
    except ValueError:
        rel_posix = file_path.relative_to(target_root).as_posix()
    return any(rel_posix == prefix or rel_posix.startswith(f"{prefix}/") for prefix in exclude_dirs)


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
