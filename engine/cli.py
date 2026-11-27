"""CLI entrypoint for the universal Topdown tree-sitter engine."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from engine.baseline import BaselineCounts

from engine.coverage import (
    SKIP_DIRS,
    CoverageStats,
    ScanTargets,
    collect_supported_files,
    format_coverage_details,
    format_coverage_summary,
)
from engine.models import format_rule_label
from engine.specs import is_svelte_path, spec_for_path

WAIVER_SCAN_PATTERN = re.compile(
    r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\\n])*`)|((?:#|//)[^\n]*)"""
)
WAIVER_MARKER_PATTERN = re.compile(r"\btopdown-ignore\b")


@dataclass(frozen=True)
class EngineOptions:
    paths: tuple[str, ...]
    as_json: bool
    config_path: Path | None
    outline: bool = False
    receipt: bool = False
    xray: bool = False
    refactor_plan: bool = False
    changed_ref: str | None = None
    write_baseline: Path | None = None
    baseline_path: Path | None = None


@dataclass(frozen=True)
class ReceiptStats:
    files_checked: int
    waivers: int
    boundaries_enabled: bool
    pure_dirs_count: int
    coverage: CoverageStats
    changed_filter: str | None = None
    surfaces: tuple[object, ...] = ()
    cc_hotspots: tuple[object, ...] = ()
    baseline_suppressed: int | None = None


class TargetAnalysis(NamedTuple):
    """Collected structural violations, waiver count, surface signals, and CC hotspots for a scan."""

    violations: list[object]
    waivers: int
    surfaces: tuple[object, ...]
    cc_hotspots: tuple[object, ...] = ()


# [L0]
def main() -> int:
    subcommand_exit = dispatch_subcommand(sys.argv[1:])
    if subcommand_exit is not None:
        return subcommand_exit
    options = parse_cli_args(sys.argv[1:])
    if options is None:
        print(
            "Usage: topdown [init ...] | [rules [--list] [<pack> ...]] | [hook [--always]] | [setup ...] | [uninstall ...] | [--json] [--outline] [--receipt] [--xray] [--refactor-plan] [--changed[=<ref>]] [--baseline <file>] [--write-baseline <file>] [--config topdown.toml] <path> [...]",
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
    baseline_counts: BaselineCounts | None = None
    if options.baseline_path is not None:
        from engine.baseline import load_baseline_counts

        baseline_counts, baseline_err = load_baseline_counts(options.baseline_path)
        if baseline_err is not None or baseline_counts is None:
            print(baseline_err or f"Invalid baseline file: {options.baseline_path}", file=sys.stderr)
            return 2
    if options.refactor_plan:
        from engine.refactor_plan import run_engine_refactor_plan

        return run_engine_refactor_plan(
            options.paths,
            boundary_cfg,
            first_target=first_target,
            as_json=options.as_json,
            changed_ref=options.changed_ref,
            baseline_counts=baseline_counts,
        )
    targets, coverage, target_error = resolve_scan_targets(options, boundary_cfg, first_target)
    if target_error is not None or targets is None or coverage is None:
        print(target_error or "Failed to resolve scan targets.", file=sys.stderr)
        return 2
    if options.outline:
        return run_engine_outline(
            targets, outline_source, coverage=coverage, as_json=options.as_json, changed_filter=options.changed_ref
        )
    if options.xray:
        from engine.xray import run_engine_xray

        return run_engine_xray(
            targets, boundary_cfg, coverage=coverage, as_json=options.as_json, changed_filter=options.changed_ref
        )
    analysis, run_error = analyze_target_files(
        targets, boundary_cfg, count_waivers=options.receipt, collect_surfaces=options.receipt
    )
    if run_error is not None:
        print(run_error, file=sys.stderr)
        return 2
    return finalize_analysis_output(
        options,
        analysis,
        coverage,
        first_target=first_target,
        boundary_cfg=boundary_cfg,
        baseline_counts=baseline_counts,
    )


# [L1]
def dispatch_subcommand(argv: list[str]) -> int | None:
    if argv[:1] == ["init"]:
        from engine.init_cmd import run_init_cli

        return run_init_cli(argv[1:])
    if argv[:1] == ["rules"]:
        from engine.assets import run_rules_cli

        return run_rules_cli(argv[1:])
    if argv[:1] == ["hook"]:
        from engine.hook_cmd import run_hook_cli

        return run_hook_cli(argv[1:])
    if argv[:1] == ["setup"]:
        from engine.setup_cmd import run_setup_cli

        return run_setup_cli(argv[1:])
    if argv[:1] == ["uninstall"]:
        from engine.setup_cmd import run_uninstall_cli

        return run_uninstall_cli(argv[1:])
    return None


# [L0]
def resolve_scan_targets(
    options: EngineOptions,
    boundary_cfg: object,
    first_target: Path,
) -> tuple[ScanTargets | None, CoverageStats | None, str | None]:
    from engine.boundaries import BoundaryConfig

    cfg = boundary_cfg if isinstance(boundary_cfg, BoundaryConfig) else None
    exclude_dirs = cfg.exclude_dirs if cfg is not None else ()
    exclude_root = cfg.root_dir if cfg is not None else None
    targets, file_error = collect_supported_files(
        options.paths, exclude_dirs=exclude_dirs, exclude_root=exclude_root
    )
    if file_error is not None:
        return None, None, file_error
    if options.changed_ref is not None:
        from engine.git_diff import filter_targets_to_changed, resolve_changed_paths

        changed_paths, git_error = resolve_changed_paths(first_target, options.changed_ref)
        if git_error is not None or changed_paths is None:
            return None, None, git_error or "Failed to resolve git changed paths."
        targets = filter_targets_to_changed(targets, changed_paths)
    coverage = CoverageStats(
        files_checked=len(targets.files),
        files_partial=targets.partial_files,
        partial_scopes=targets.partial_scopes,
        files_excluded=targets.excluded_count,
        files_unsupported=targets.unsupported_files,
        unsupported_extensions=targets.unsupported_extensions,
    )
    return targets, coverage, None


# [L1]
def finalize_analysis_output(
    options: EngineOptions,
    analysis: TargetAnalysis,
    coverage: CoverageStats,
    *,
    first_target: Path,
    boundary_cfg: object,
    baseline_counts: BaselineCounts | None,
) -> int:
    from engine.models import Violation

    violations = analysis.violations
    baseline_suppressed: int | None = None
    if options.write_baseline is not None:
        from engine.baseline import resolve_baseline_root, write_baseline_file

        baseline_root = resolve_baseline_root(first_target, boundary_cfg)
        typed_violations = [entry for entry in violations if isinstance(entry, Violation)]
        try:
            entry_count = write_baseline_file(options.write_baseline, typed_violations, baseline_root)
        except OSError as exc:
            print(f"Unable to write baseline file {options.write_baseline}: {exc}", file=sys.stderr)
            return 2
        print(f"Wrote {entry_count} baseline entries to {options.write_baseline}", file=sys.stderr)
        return 0
    if options.baseline_path is not None and baseline_counts is not None:
        from engine.baseline import filter_with_baseline, resolve_baseline_root

        baseline_root = resolve_baseline_root(first_target, boundary_cfg)
        typed_violations = [entry for entry in violations if isinstance(entry, Violation)]
        filtered = filter_with_baseline(typed_violations, baseline_counts, baseline_root)
        violations = list(filtered.remaining)
        baseline_suppressed = filtered.suppressed_count
    if options.receipt:
        receipt_stats = ReceiptStats(
            files_checked=coverage.files_checked,
            waivers=analysis.waivers,
            boundaries_enabled=boundary_cfg is not None and (bool(boundary_cfg.pure_dirs) or boundary_cfg.exhaustive_dirs),
            pure_dirs_count=len(boundary_cfg.pure_dirs) if boundary_cfg is not None else 0,
            coverage=coverage,
            changed_filter=options.changed_ref,
            surfaces=analysis.surfaces,
            cc_hotspots=analysis.cc_hotspots,
            baseline_suppressed=baseline_suppressed,
        )
        print(format_verification_receipt(receipt_stats, violations))
    else:
        emit_violations(
            violations,
            coverage,
            as_json=options.as_json,
            changed_filter=options.changed_ref,
            baseline_suppressed=baseline_suppressed,
        )
    return 1 if violations else 0


# [L1]
def run_engine_outline(
    targets: ScanTargets,
    outline_fn: object,
    *,
    coverage: CoverageStats,
    as_json: bool,
    changed_filter: str | None = None,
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
        text_output = format_engine_outline_text(payload)
        if text_output:
            print(text_output)
    print(format_coverage_summary(coverage, changed_filter=changed_filter), file=sys.stderr)
    return 0


# [L1]
def analyze_target_files(
    targets: ScanTargets,
    boundary_cfg: object,
    *,
    count_waivers: bool,
    collect_surfaces: bool = False,
) -> tuple[TargetAnalysis, str | None]:
    from engine.analyzer import analyze_source
    from engine.boundaries import BoundaryConfig, check_file_boundaries
    from engine.svelte import SvelteParseError

    surface_collector = None
    hotspot_collector = None
    if collect_surfaces:
        from engine.debt_checks import collect_file_cc_hotspots
        from engine.surface import collect_file_surface

        surface_collector = collect_file_surface
        hotspot_collector = collect_file_cc_hotspots
    cfg = boundary_cfg if isinstance(boundary_cfg, BoundaryConfig) else None
    require_tier_tags = cfg.require_tier_tags if cfg is not None else True
    has_boundaries = cfg is not None and (bool(cfg.pure_dirs) or cfg.exhaustive_dirs)
    all_violations: list[object] = []
    waiver_count = 0
    surfaces: list[object] = []
    cc_hotspots: list[object] = []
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
            surface_entry = surface_collector(source_text, file_path, cfg) if surface_collector is not None else None
            surfaces.extend((surface_entry,) if surface_entry is not None else ())
            hotspot_entries, _ = hotspot_collector(source_text, str(file_path)) if hotspot_collector is not None else ((), 0.0)
            cc_hotspots.extend(hotspot_entries)
        except (OSError, UnicodeDecodeError) as exc:
            return TargetAnalysis([], 0, ()), f"Error reading {file_path}: {exc}"
        except SvelteParseError as exc:
            return TargetAnalysis([], 0, ()), str(exc)
        except Exception as exc:
            return TargetAnalysis([], 0, ()), f"Engine error on {file_path}: {exc}"
    return TargetAnalysis(all_violations, waiver_count, tuple(surfaces), tuple(cc_hotspots)), None


# [L2]
def format_verification_receipt(stats: ReceiptStats, violations: list[object]) -> str:
    from engine.surface import FileSurface, classify_verification_surface

    boundary_violations = [entry for entry in violations if getattr(entry, "rule", "") == "CANON-02"]
    scope = f" across {stats.pure_dirs_count} pure_dirs" if stats.pure_dirs_count > 0 else ""
    if boundary_violations:
        boundary_status = "FAIL"
        boundary_detail = f"{len(boundary_violations)} CANON-02 violations{scope}"
    elif stats.boundaries_enabled:
        boundary_status = "PASS"
        boundary_detail = f"0 CANON-02 violations{scope}"
    else:
        boundary_status = "Opt-in"
        boundary_detail = "No pure_dirs configured in topdown.toml"
    structural_status = "FAIL" if violations else "PASS"
    coverage_detail = format_coverage_details(stats.coverage)
    scope_suffix = f" (changed filter: {stats.changed_filter})" if stats.changed_filter is not None else ""
    typed_surfaces = tuple(entry for entry in stats.surfaces if isinstance(entry, FileSurface))
    surface_status, surface_detail = classify_verification_surface(typed_surfaces)
    raw_not_proven = ", ".join(stats.coverage.not_proven)
    not_proven_detail = f"{raw_not_proven[0].upper()}{raw_not_proven[1:]}" if raw_not_proven else "None"
    lines = [
        "## Topdown Verification Receipt",
        "",
        "| Check | Status | Details |",
        "|---|---|---|",
        f"| **Structural Compliance** | {structural_status} | {stats.files_checked} files checked{scope_suffix}, {len(violations)} violations |",
        f"| **Coverage & Scope** | tree-sitter | {coverage_detail} |",
        f"| **Override Waivers (`CANON-08`)** | {stats.waivers} waivers | Explicit `topdown-ignore` annotations across checked files |",
        f"| **Boundary Integrity (`CANON-02`)** | {boundary_status} | {boundary_detail} |",
        f"| **Verification Surface** | {surface_status} | {surface_detail} |",
    ]
    hotspot_row = format_hotspot_receipt_row(stats.cc_hotspots)
    if hotspot_row is not None:
        lines.append(hotspot_row)
    if stats.baseline_suppressed is not None:
        lines.append(
            f"| **Baseline Ratchet** | Active | "
            f"{stats.baseline_suppressed} preexisting suppressed, {len(violations)} new |"
        )
    lines.append(f"| **Not Statically Verified** | Advisory | {not_proven_detail} |")
    if violations:
        lines.extend(["", "### Violations", ""])
        for entry in violations:
            label = format_rule_label(entry.rule, getattr(entry, "category", None))
            lines.append(f"- {entry.path}:{entry.line}: {label} {entry.message}")
    return "\n".join(lines)


# [L2]
def emit_violations(
    violations: list[object],
    coverage: CoverageStats,
    *,
    as_json: bool,
    changed_filter: str | None = None,
    baseline_suppressed: int | None = None,
) -> None:
    if as_json:
        envelope: dict[str, object] = {
            "backend": "tree-sitter",
            "coverage": asdict(coverage),
        }
        if changed_filter is not None:
            envelope["changed_filter"] = changed_filter
        if baseline_suppressed is not None:
            envelope["baseline_suppressed"] = baseline_suppressed
        envelope["violations"] = [asdict(entry) for entry in violations]
        print(json.dumps(envelope, indent=2))
        return
    for entry in violations:
        label = format_rule_label(entry.rule, getattr(entry, "category", None))
        print(f"{entry.path}:{entry.line}: {label} {entry.message}")
    print(
        format_coverage_summary(
            coverage,
            violation_count=len(violations),
            changed_filter=changed_filter,
            baseline_suppressed=baseline_suppressed,
        ),
        file=sys.stderr,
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
    xray = False
    refactor_plan = False
    changed_ref: str | None = None
    config_path: Path | None = None
    write_baseline: Path | None = None
    baseline_path: Path | None = None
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
        elif token == "--xray":
            xray = True
        elif token == "--refactor-plan":
            refactor_plan = True
        elif token == "--changed":
            changed_ref = "HEAD"
        elif token.startswith("--changed=") and not token[len("--changed=") :].strip():
            return None
        elif token.startswith("--changed="):
            changed_ref = token[len("--changed=") :]
        elif token == "--config" and idx + 1 < len(raw_args):
            config_path = Path(raw_args[idx + 1])
            idx += 1
        elif token.startswith("--config="):
            config_path = Path(token[len("--config=") :])
        elif token == "--write-baseline" and idx + 1 < len(raw_args) and raw_args[idx + 1].strip():
            write_baseline = Path(raw_args[idx + 1])
            idx += 1
        elif token.startswith("--write-baseline=") and not token[len("--write-baseline=") :].strip():
            return None
        elif token.startswith("--write-baseline="):
            write_baseline = Path(token[len("--write-baseline=") :])
        elif token == "--baseline" and idx + 1 < len(raw_args) and raw_args[idx + 1].strip():
            baseline_path = Path(raw_args[idx + 1])
            idx += 1
        elif token.startswith("--baseline=") and not token[len("--baseline=") :].strip():
            return None
        elif token.startswith("--baseline="):
            baseline_path = Path(token[len("--baseline=") :])
        elif token.startswith("-"):
            return None
        else:
            paths.append(token)
        idx += 1
    active_modes = (
        int(outline) + int(receipt) + int(xray) + int(refactor_plan) + int(write_baseline is not None)
    )
    if (
        not paths
        or active_modes > 1
        or (receipt and as_json)
        or (write_baseline is not None and baseline_path is not None)
        or (baseline_path is not None and (outline or xray))
    ):
        return None
    return EngineOptions(
        paths=tuple(paths),
        as_json=as_json,
        config_path=config_path,
        outline=outline,
        receipt=receipt,
        xray=xray,
        refactor_plan=refactor_plan,
        changed_ref=changed_ref,
        write_baseline=write_baseline,
        baseline_path=baseline_path,
    )


# [L3]
def format_hotspot_receipt_row(cc_hotspots: tuple[object, ...]) -> str | None:
    if not cc_hotspots:
        return None
    from engine.debt_checks import CcHotspot

    typed_hotspots = tuple(entry for entry in cc_hotspots if isinstance(entry, CcHotspot))
    if not typed_hotspots:
        return None
    hotspot_files = len({entry.path for entry in typed_hotspots})
    max_cc = max(entry.cc for entry in typed_hotspots)
    return (
        f"| **Complexity Hotspots (`CC > 10`)** | Advisory | "
        f"{len(typed_hotspots)} functions across {hotspot_files} files (max CC={max_cc}) |"
    )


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
