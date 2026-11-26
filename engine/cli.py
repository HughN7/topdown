"""CLI entrypoint for the universal Topdown tree-sitter engine."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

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
            "Usage: topdown [init [dir] [--dry-run] [--force] [--json]] | [--json] [--outline] [--receipt] [--xray] [--config topdown.toml] <path> [...]",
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
    if options.xray:
        from engine.xray import run_engine_xray

        return run_engine_xray(targets, boundary_cfg, coverage=coverage, as_json=options.as_json)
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
    raw_not_proven = ", ".join(stats.coverage.not_proven)
    not_proven_detail = f"{raw_not_proven[0].upper()}{raw_not_proven[1:]}" if raw_not_proven else "None"
    lines = [
        "## Topdown Verification Receipt",
        "",
        "| Check | Status | Details |",
        "|---|---|---|",
        f"| **Structural Compliance** | {structural_status} | {stats.files_checked} files checked, {len(violations)} violations |",
        f"| **Coverage & Scope** | tree-sitter | {coverage_detail} |",
        f"| **Override Waivers (`CANON-08`)** | {stats.waivers} waivers | Explicit `topdown-ignore` annotations across checked files |",
        f"| **Boundary Integrity (`CANON-02`)** | {boundary_status} | {boundary_detail} |",
        f"| **Not Statically Verified** | Advisory | {not_proven_detail} |",
    ]
    if violations:
        lines.extend(["", "### Violations", ""])
        for entry in violations:
            label = format_rule_label(entry.rule, getattr(entry, "category", None))
            lines.append(f"- {entry.path}:{entry.line}: {label} {entry.message}")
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
        label = format_rule_label(entry.rule, getattr(entry, "category", None))
        print(f"{entry.path}:{entry.line}: {label} {entry.message}")
    print(format_coverage_summary(coverage, violation_count=len(violations)), file=sys.stderr)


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
        elif token == "--xray":
            xray = True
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
    active_modes = int(outline) + int(receipt) + int(xray)
    if not paths or active_modes > 1 or (receipt and as_json):
        return None
    return EngineOptions(
        paths=tuple(paths),
        as_json=as_json,
        config_path=config_path,
        outline=outline,
        receipt=receipt,
        xray=xray,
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
