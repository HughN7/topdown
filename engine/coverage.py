"""Scan target discovery, exclusion accounting, and coverage formatting for Topdown CLI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from engine.specs import NOT_STATICALLY_PROVEN, SVELTE_PARTIAL_SCOPE, is_svelte_path, spec_for_path

SKIP_DIRS = frozenset({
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
})


@dataclass(frozen=True)
class ScanTargets:
    files: tuple[Path, ...]
    partial_files: int = 0
    partial_scopes: tuple[str, ...] = ()
    excluded_count: int = 0
    unsupported_files: int = 0
    unsupported_extensions: tuple[str, ...] = ()


@dataclass(frozen=True)
class CoverageStats:
    files_checked: int
    files_partial: int
    partial_scopes: tuple[str, ...]
    files_excluded: int
    files_unsupported: int
    unsupported_extensions: tuple[str, ...]
    not_proven: tuple[str, ...] = NOT_STATICALLY_PROVEN


@dataclass(frozen=True)
class DirScanResult:
    files: tuple[Path, ...]
    partial_files: int
    excluded_count: int
    unsupported_files: int
    unsupported_extensions: frozenset[str]


# [L1]
def collect_supported_files(
    raw_paths: tuple[str, ...],
    *,
    exclude_dirs: tuple[str, ...] = (),
    exclude_root: Path | None = None,
    svelte_supported: bool = True,
) -> tuple[ScanTargets, str | None]:
    collected: list[Path] = []
    partial_files = 0
    excluded_count = 0
    unsupported_files = 0
    unsupported_exts: set[str] = set()
    for raw_entry in raw_paths:
        target = Path(raw_entry)
        if not target.exists():
            return ScanTargets(files=()), f"Path not found: {raw_entry}"
        if target.is_dir():
            dir_scan = scan_directory_targets(
                target,
                exclude_dirs=exclude_dirs,
                exclude_root=exclude_root,
                svelte_supported=svelte_supported,
            )
            collected.extend(dir_scan.files)
            partial_files += dir_scan.partial_files
            excluded_count += dir_scan.excluded_count
            unsupported_files += dir_scan.unsupported_files
            unsupported_exts.update(dir_scan.unsupported_extensions)
            continue
        if not is_supported_target(target, svelte_supported=svelte_supported):
            ext_label = describe_file_extension(target)
            return ScanTargets(files=()), f"Unsupported input file '{raw_entry}' (extension '{ext_label}')."
        collected.append(target)
        partial_files += 1 if is_svelte_path(target) else 0
    sorted_exts = tuple(sorted(unsupported_exts))
    partial_scopes = (SVELTE_PARTIAL_SCOPE,) if partial_files > 0 else ()
    targets = ScanTargets(
        files=tuple(collected),
        partial_files=partial_files,
        partial_scopes=partial_scopes,
        excluded_count=excluded_count,
        unsupported_files=unsupported_files,
        unsupported_extensions=sorted_exts,
    )
    if not collected:
        ext_detail = f" ({', '.join(sorted_exts)})" if sorted_exts else ""
        paths_label = ", ".join(raw_paths)
        return targets, (
            f"0 supported source files found under {paths_label}: "
            f"0 checked, {excluded_count} excluded, {unsupported_files} unsupported{ext_detail}."
        )
    return targets, None


# [L2]
def scan_directory_targets(
    target_dir: Path,
    *,
    exclude_dirs: tuple[str, ...],
    exclude_root: Path | None,
    svelte_supported: bool,
) -> DirScanResult:
    files: list[Path] = []
    partial_files = 0
    excluded_count = 0
    unsupported_files = 0
    unsupported_exts: set[str] = set()
    for path in sorted(target_dir.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(target_dir).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if is_config_excluded_path(path, target_dir, exclude_dirs=exclude_dirs, exclude_root=exclude_root):
            excluded_count += 1
            continue
        if is_supported_target(path, svelte_supported=svelte_supported):
            files.append(path)
            partial_files += 1 if is_svelte_path(path) else 0
            continue
        unsupported_files += 1
        unsupported_exts.add(describe_file_extension(path))
    return DirScanResult(
        files=tuple(files),
        partial_files=partial_files,
        excluded_count=excluded_count,
        unsupported_files=unsupported_files,
        unsupported_extensions=frozenset(unsupported_exts),
    )


# [L2]
def format_coverage_summary(
    coverage: CoverageStats,
    *,
    violation_count: int | None = None,
    changed_filter: str | None = None,
    baseline_suppressed: int | None = None,
) -> str:
    details = format_coverage_details(coverage)
    scope_note = f" (changed filter: {changed_filter})" if changed_filter is not None else ""
    if violation_count is None:
        return f"topdown [tree-sitter]: {details}{scope_note}"
    baseline_note = f", {baseline_suppressed} baseline-suppressed" if baseline_suppressed is not None else ""
    return (
        f"topdown [tree-sitter]: {details}, {violation_count} violations"
        f"{baseline_note}{scope_note}; structural-only (behavioral/async paths unverified)"
    )


# [L3]
def format_coverage_details(coverage: CoverageStats) -> str:
    if coverage.files_partial > 0 and coverage.partial_scopes:
        partial_part = f" ({coverage.files_partial} partial: {'; '.join(coverage.partial_scopes)})"
    elif coverage.files_partial > 0:
        partial_part = f" ({coverage.files_partial} partial)"
    else:
        partial_part = ""
    ext_part = (
        f" ({', '.join(coverage.unsupported_extensions)})"
        if coverage.files_unsupported > 0 and coverage.unsupported_extensions
        else ""
    )
    return (
        f"{coverage.files_checked} checked{partial_part}, "
        f"{coverage.files_excluded} excluded, "
        f"{coverage.files_unsupported} unsupported{ext_part}"
    )


# [L3]
def is_config_excluded_path(
    file_path: Path,
    target_root: Path,
    *,
    exclude_dirs: tuple[str, ...],
    exclude_root: Path | None,
) -> bool:
    if not exclude_dirs:
        return False
    base = exclude_root if exclude_root is not None else target_root.resolve()
    try:
        rel_posix = file_path.resolve().relative_to(base).as_posix()
    except ValueError:
        rel_posix = file_path.relative_to(target_root).as_posix()
    return any(rel_posix == prefix or rel_posix.startswith(f"{prefix}/") for prefix in exclude_dirs)


# [L3]
def is_supported_target(file_path: Path, *, svelte_supported: bool) -> bool:
    if file_path.name.lower().endswith(".d.ts"):
        return False
    return spec_for_path(file_path) is not None or (svelte_supported and is_svelte_path(file_path))


# [L3]
def describe_file_extension(file_path: Path) -> str:
    lower_name = file_path.name.lower()
    if lower_name.endswith(".d.ts"):
        return ".d.ts"
    return file_path.suffix.lower() or "(no ext)"
