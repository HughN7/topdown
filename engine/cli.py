"""CLI entrypoint for the universal Topdown tree-sitter engine."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from engine.specs import is_svelte_path, spec_for_path

WAIVER_SCAN_PATTERN = re.compile(
    r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\\n])*`)|((?:#|//)[^\n]*)"""
)
WAIVER_MARKER_PATTERN = re.compile(r"\btopdown-ignore\b")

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
})


@dataclass(frozen=True)
class EngineOptions:
    paths: tuple[str, ...]
    as_json: bool
    config_path: Path | None
    outline: bool = False
    receipt: bool = False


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


@dataclass(frozen=True)
class DirScanResult:
    files: tuple[Path, ...]
    partial_files: int
    excluded_count: int
    unsupported_files: int
    unsupported_extensions: frozenset[str]


@dataclass(frozen=True)
class ReceiptStats:
    files_checked: int
    waivers: int
    boundaries_enabled: bool
    pure_dirs_count: int
    coverage: CoverageStats


# [L0]
def main() -> int:
    if sys.argv[1:2] == ["init"]:
        from engine.init_cmd import run_init_cli

        return run_init_cli(sys.argv[2:])
    options = parse_cli_args(sys.argv[1:])
    if options is None:
        print(
            "Usage: topdown [init [dir] [--dry-run] [--force] [--json]] | [--json] [--outline] [--receipt] [--config topdown.toml] <path> [...]",
            file=sys.stderr,
        )
        return 2
    try:
        from engine.analyzer import outline_source
        from engine.boundaries import load_boundary_config
    except ImportError as exc:
        print(f"Missing optional engine dependency: {exc}.", file=sys.stderr)
        return 2
    first_raw = Path(options.paths[0])
    if not first_raw.exists():
        print(f"Path not found: {options.paths[0]}", file=sys.stderr)
        return 2
    first_target = first_raw.resolve()
    config_root = first_target if first_target.is_dir() else first_target.parent
    boundary_cfg, cfg_error = load_boundary_config(config_root, options.config_path)
    if cfg_error is not None:
        print(cfg_error, file=sys.stderr)
        return 2
    exclude_dirs = boundary_cfg.exclude_dirs if boundary_cfg is not None else ()
    exclude_root = boundary_cfg.root_dir if boundary_cfg is not None else None
    targets, file_error = collect_supported_files(
        options.paths, exclude_dirs=exclude_dirs, exclude_root=exclude_root
    )
    if file_error is not None:
        print(file_error, file=sys.stderr)
        return 2
    coverage = CoverageStats(
        files_checked=len(targets.files),
        files_partial=targets.partial_files,
        partial_scopes=targets.partial_scopes,
        files_excluded=targets.excluded_count,
        files_unsupported=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
    )
    if options.outline:
        return run_engine_outline(targets, outline_source, coverage=coverage, as_json=options.as_json)
    all_violations, waiver_count, run_error = analyze_target_files(
        targets, boundary_cfg, count_waivers=options.receipt
    )
    if run_error is not None:
        print(run_error, file=sys.stderr)
        return 2
    if options.receipt:
        receipt_stats = ReceiptStats(
            files_checked=coverage.files_checked,
            waivers=waiver_count,
            boundaries_enabled=boundary_cfg is not None and bool(boundary_cfg.pure_dirs),
            pure_dirs_count=len(boundary_cfg.pure_dirs) if boundary_cfg is not None else 0,
            coverage=coverage,
        )
        print(format_verification_receipt(receipt_stats, all_violations))
    else:
        emit_violations(all_violations, coverage, as_json=options.as_json)
    return 1 if all_violations else 0


# [L1]
def run_engine_outline(
    targets: ScanTargets,
    outline_fn: object,
    *,
    coverage: CoverageStats,
    as_json: bool,
) -> int:
    from engine.svelte import SvelteParseError

    payload: list[dict[str, object]] = []
    for file_path in targets.files:
        try:
            source_text = file_path.read_text(encoding="utf-8")
            functions = outline_fn(source_text, str(file_path))  # type: ignore[operator]
        except (OSError, UnicodeDecodeError) as exc:
            print(f"Error reading {file_path}: {exc}", file=sys.stderr)
            return 2
        except SvelteParseError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"Engine error on {file_path}: {exc}", file=sys.stderr)
            return 2
        payload.append({"path": str(file_path), "functions": functions})
    if as_json:
        print(json.dumps(payload, indent=2))
    else:
        print(format_engine_outline_text(payload))
    print(format_coverage_summary(coverage), file=sys.stderr)
    return 0


# [L1]
def analyze_target_files(
    targets: ScanTargets,
    boundary_cfg: object,
    *,
    count_waivers: bool,
) -> tuple[list[object], int, str | None]:
    from engine.analyzer import analyze_source
    from engine.boundaries import BoundaryConfig, check_file_boundaries
    from engine.svelte import SvelteParseError

    cfg = boundary_cfg if isinstance(boundary_cfg, BoundaryConfig) else None
    require_tier_tags = cfg.require_tier_tags if cfg is not None else True
    has_boundaries = cfg is not None and bool(cfg.pure_dirs)
    all_violations: list[object] = []
    waiver_count = 0
    for file_path in targets.files:
        try:
            source_text = file_path.read_text(encoding="utf-8")
            file_violations = analyze_source(source_text, str(file_path), require_tier_tags=require_tier_tags)
            boundary_violations = (
                check_file_boundaries(source_text, file_path, cfg)
                if has_boundaries and cfg is not None
                else []
            )
            all_violations.extend(file_violations + boundary_violations)
            waiver_count += count_waiver_comments(source_text) if count_waivers else 0
        except (OSError, UnicodeDecodeError) as exc:
            return [], 0, f"Error reading {file_path}: {exc}"
        except SvelteParseError as exc:
            return [], 0, str(exc)
        except Exception as exc:
            return [], 0, f"Engine error on {file_path}: {exc}"
    return all_violations, waiver_count, None


# [L1]
def format_verification_receipt(stats: ReceiptStats, violations: list[object]) -> str:
    boundary_violations = [entry for entry in violations if getattr(entry, "rule", "") == "CANON-02"]
    if boundary_violations:
        boundary_status = "FAIL"
        scope = f" across {stats.pure_dirs_count} pure_dirs" if stats.pure_dirs_count > 0 else ""
        boundary_detail = f"{len(boundary_violations)} CANON-02 violations{scope}"
    elif stats.boundaries_enabled:
        boundary_status = "PASS"
        boundary_detail = f"0 CANON-02 violations across {stats.pure_dirs_count} pure_dirs"
    else:
        boundary_status = "Opt-in"
        boundary_detail = "No pure_dirs configured in topdown.toml"
    structural_status = "FAIL" if violations else "PASS"
    coverage_detail = format_coverage_details(stats.coverage)
    lines = [
        "## Topdown Verification Receipt",
        "",
        "| Check | Status | Details |",
        "|---|---|---|",
        f"| **Structural Compliance** | {structural_status} | {stats.files_checked} files checked, {len(violations)} violations |",
        f"| **Coverage & Scope** | tree-sitter | {coverage_detail} |",
        f"| **Override Waivers (`CANON-08`)** | {stats.waivers} waivers | Explicit `topdown-ignore` annotations across checked files |",
        f"| **Boundary Integrity (`CANON-02`)** | {boundary_status} | {boundary_detail} |",
    ]
    if violations:
        lines.extend(["", "### Violations", ""])
        for entry in violations:
            lines.append(f"- {entry.path}:{entry.line}: [{entry.rule}] {entry.message}")
    return "\n".join(lines)


# [L1]
def emit_violations(
    violations: list[object],
    coverage: CoverageStats,
    *,
    as_json: bool,
) -> None:
    if as_json:
        envelope = {
            "backend": "tree-sitter",
            "coverage": asdict(coverage),
            "violations": [asdict(entry) for entry in violations],
        }
        print(json.dumps(envelope, indent=2))
        return
    for entry in violations:
        print(f"{entry.path}:{entry.line}: [{entry.rule}] {entry.message}")
    print(format_coverage_summary(coverage, violation_count=len(violations)), file=sys.stderr)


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
    partial_scopes: tuple[str, ...] = ()
    if partial_files > 0:
        from engine.svelte import SVELTE_PARTIAL_SCOPE

        partial_scopes = (SVELTE_PARTIAL_SCOPE,)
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
) -> str:
    details = format_coverage_details(coverage)
    if violation_count is None:
        return f"topdown [tree-sitter]: {details}"
    return f"topdown [tree-sitter]: {details}, {violation_count} violations"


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
def format_engine_outline_text(payload: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for file_entry in payload:
        lines = [str(file_entry["path"])]
        functions = file_entry["functions"]
        if not isinstance(functions, list) or not functions:
            lines.append("  (no top-level functions)")
            blocks.append("\n".join(lines))
            continue
        for fn_entry in functions:
            declared = fn_entry["declared_tier"]
            valid = fn_entry["valid_tiers"]
            range_badge = f"[{valid[0]}..{valid[-1]}]" if len(valid) > 1 else "[invalid]"
            inferred_badge = f"[{valid[0]}]" if len(valid) == 1 else range_badge
            badge = f"[{declared}]" if declared is not None else inferred_badge
            script_kind = fn_entry.get("script_kind")
            scope_prefix = f"[{script_kind}] " if isinstance(script_kind, str) and script_kind else ""
            callers = fn_entry["callers"]
            callees = fn_entry["callees"]
            callers_part = f" <- {', '.join(callers)}" if callers else ""
            callees_part = f" -> {', '.join(callees)}" if callees else ""
            span = f"(L{fn_entry['start_line']}-L{fn_entry['end_line']}, {fn_entry['line_count']}L)"
            lines.append(f"  {scope_prefix}{badge} {fn_entry['name']} {span}{callers_part}{callees_part}")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


# [L3]
def parse_cli_args(raw_args: list[str]) -> EngineOptions | None:
    as_json = False
    outline = False
    receipt = False
    config_path: Path | None = None
    paths: list[str] = []
    idx = 0
    while idx < len(raw_args):
        token = raw_args[idx]
        if token == "--json":
            as_json = True
        elif token == "--outline":
            outline = True
        elif token == "--receipt":
            receipt = True
        elif token == "--config" and idx + 1 < len(raw_args):
            config_path = Path(raw_args[idx + 1])
            idx += 1
        elif token.startswith("--config="):
            config_path = Path(token[len("--config=") :])
        elif token.startswith("-"):
            return None
        else:
            paths.append(token)
        idx += 1
    if not paths or (receipt and (outline or as_json)):
        return None
    return EngineOptions(
        paths=tuple(paths),
        as_json=as_json,
        config_path=config_path,
        outline=outline,
        receipt=receipt,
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


# [L3]
def count_waiver_comments(source_text: str) -> int:
    waiver_count = 0
    for line in source_text.splitlines():
        comments = (match.group(1) for match in WAIVER_SCAN_PATTERN.finditer(line) if match.group(1))
        if any(WAIVER_MARKER_PATTERN.search(comment) for comment in comments):
            waiver_count += 1
    return waiver_count


if __name__ == "__main__":
    raise SystemExit(main())
