"""`topdown config show|enable|disable|set|reset`: deterministic topdown.toml editing."""

from __future__ import annotations

import json
import sys
import tomllib
from collections.abc import Collection, Sequence
from dataclasses import asdict
from pathlib import Path

from topdown.core.bands import band_payload
from topdown.core.boundary_coverage import CoverageRow, boundary_coverage
from topdown.core.config import (
    TopdownConfig,
    is_rule_enabled,
    load_config_from_toml,
    mutate_rule_config,
)
from topdown.core.config_overrides import config_for_path, matching_overrides
from topdown.shell.config_origin import origin_phrase, stricter_than_disk_notes
from topdown.shell.git import blob_text, git_root_of, probe_dir_of
from topdown.shell.hook import is_lock_enabled
from topdown.shell.hook_basis import HookBasis, basis_for
from topdown.shell.runner import (
    CONFIG_FILENAME,
    find_config_path,
    load_effective_config,
    relative_posix,
)
from topdown.shell.workspace_config import workspace_root_for

ACTIONS = ("show", "enable", "disable", "set", "reset")
USAGE = (
    "Usage: topdown config show [--json] [<path>] | enable <rule> | disable <rule> | "
    "set <key> <value> | reset <rule>"
)
# Boundary category -> the CANON-02 rule category its [rules] level switches (forbid: layer-import)
COVERAGE_RULE = {
    "io-import": "io-import",
    "shell-import": "shell-import",
    "unmapped-dir": "unmapped-dir",
    "layer-import": "layer-import",
    "forbid": "layer-import",
}
ACTIVE_LABEL = {
    "io-import": "pure_dirs",
    "shell-import": "shell_dirs",
    "unmapped-dir": "mapped",
    "layer-import": "layers",
}
INACTIVE_NEEDS = {
    "io-import": "needs pure_dirs",
    "shell-import": "needs pure_dirs and shell_dirs",
    "unmapped-dir": "needs exhaustive_dirs = true and a mapped directory",
    "layer-import": "needs layers",
    "forbid": "needs [[boundaries.forbid]]",
}
COVERAGE_HEADING = "[boundary coverage]"
UNREADABLE_NOTICE = (
    "Topdown: the approved {rel} at the base cannot be read ({error}); the hooks and Stop skip it "
    "and judge with {using}. Fix: a human merges a readable topdown.toml into the base branch."
)


# [L0] Entry Point: Returns The Process Exit Code (0 ok, 2 usage/validation errors)
def run_config(
    action: str,
    key: str | None = None,
    value: str | None = None,
    *,
    config_path: Path | None = None,
    as_json: bool = False,
) -> int:
    if action not in ACTIONS:
        print(f"Unknown config action '{action}'. {USAGE}", file=sys.stderr)
        return 2
    if action == "show":
        return show_config(config_path, as_json=as_json, target=key)
    if is_lock_enabled():
        print(
            f"Topdown config lock (TOPDOWN_LOCK_CONFIGS=1): Refusing 'topdown config {action}'. "
            "Refactor source code instead of weakening rules/config; "
            "ask a human to approve rule changes.",
            file=sys.stderr,
        )
        return 2
    if key is None or (action == "set" and value is None):
        print(USAGE, file=sys.stderr)
        return 2
    return edit_config(action, key, value, config_path=config_path)


# [L1] Print The Effective Merged Config (Defaults + topdown.toml Overrides), Or One Path's Config
def show_config(config_path: Path | None, *, as_json: bool, target: str | None = None) -> int:
    if target is not None:
        return show_path_config(Path(target), config_path, as_json=as_json)
    config, error = load_effective_config(Path.cwd(), config_path)
    if error is not None:
        print(error, file=sys.stderr)
        return 2
    source = config_path or find_config_path(Path.cwd())
    payload = config_payload(config, source)
    if as_json:
        print(json.dumps(payload, indent=2))
        return 0
    root_file = (
        Path(config.root_posix) / CONFIG_FILENAME
    )  # Why: no file given; judge the root's config
    basis = basis_for(root_file, config)
    notes = [
        *stricter_than_disk_notes(basis, Path(basis.current.root_posix)),
        *unreadable_approved(root_file.parent, basis),
    ]
    coverage = coverage_text(boundary_coverage(config), off=off_categories(config))
    lines = [
        *notes,
        format_config_text(payload),
        COVERAGE_HEADING,
        *(f"  {line}" for line in coverage),
    ]
    print("\n".join(lines))
    return 0


# [L2] Effective Config One File Gets: Its Governing topdown.toml, Workspace And Matching Overrides
def show_path_config(target: Path, config_path: Path | None, *, as_json: bool) -> int:
    if not target.exists():
        print(f"Path not found: {target}", file=sys.stderr)
        return 2
    start = target if target.is_dir() else target.parent
    config, error = load_effective_config(start, config_path)
    if error is not None:
        print(error, file=sys.stderr)
        return 2
    governing = config_path.resolve() if config_path is not None else find_config_path(start)
    rel_posix = relative_posix(target, Path(config.root_posix))
    payload = config_payload(config_for_path(config, rel_posix), governing)
    payload |= path_payload(config, rel_posix, governing)
    if as_json:
        print(json.dumps(payload, indent=2))
        return 0
    judged = target if not target.is_dir() else target / CONFIG_FILENAME
    basis = basis_for(judged, config)  # the same basis the hooks build for this file
    notes = [
        *stricter_than_disk_notes(basis, Path(basis.current.root_posix)),
        *unreadable_approved(judged.parent, basis),
    ]
    coverage = coverage_text(boundary_coverage(config), off=off_categories(config))
    lines = [format_path_header(payload), *notes, format_config_text(payload)]
    print("\n".join([*lines, COVERAGE_HEADING, *(f"  {line}" for line in coverage)]))
    return 0


# [L3] Notice When The Nearest topdown.toml At The Base Cannot Be Read (Empty Otherwise)
def unreadable_approved(folder: Path, basis: HookBasis) -> tuple[str, ...]:
    ref = basis.base.ref
    git_root = None if ref is None else git_root_of(probe_dir_of(folder))
    if ref is None or git_root is None:
        return ()
    try:
        parts = list(folder.resolve().relative_to(git_root.resolve()).parts)
    except ValueError:
        return ()
    for count in range(len(parts), -1, -1):
        rel = "/".join([*parts[:count], CONFIG_FILENAME])
        text = blob_text(git_root, ref, rel)
        if text is None:
            continue
        try:
            _, error = load_config_from_toml(text, Path(basis.current.root_posix).as_posix())
        except tomllib.TOMLDecodeError as exc:
            error = str(exc)
        if error is None:
            return ()
        using = origin_phrase(basis.origin, config_ignored=False)
        return (UNREADABLE_NOTICE.format(rel=rel, error=error, using=using),)
    return ()


# [L3] Boundary Categories Whose CANON-02 [rules] level is off
def off_categories(config: TopdownConfig) -> frozenset[str]:
    return frozenset(
        category
        for category, rule in COVERAGE_RULE.items()
        if not is_rule_enabled("CANON-02", rule, config)
    )


# [L3] One Line Per Boundary Category: Active (What It Reads), Inactive (What It Needs), Or Off
def coverage_text(rows: Sequence[CoverageRow], off: Collection[str] = ()) -> list[str]:
    lines: list[str] = []
    for row in rows:
        if row.category in off:
            rule = COVERAGE_RULE[row.category]
            lines.append(f"{row.category}: off by [rules] (CANON-02/{rule} = off)")
        elif not row.active:
            lines.append(f"{row.category}: inactive ({INACTIVE_NEEDS[row.category]})")
        elif row.category == "forbid":  # Why: entries are flat (from, to, from, to, ...)
            pairs = zip(row.entries[0::2], row.entries[1::2], strict=True)
            reads = ", ".join(f"{source} -> {target}" for source, target in pairs)
            lines.append(f"forbid: active ({reads})")
        else:
            label = ACTIVE_LABEL[row.category]
            lines.append(f"{row.category}: active ({label}: {', '.join(row.entries)})")
    return lines


# [L3] What `config show <path>` Adds: Governing File, Its Workspace File, And Applied Globs
def path_payload(
    config: TopdownConfig, rel_posix: str, governing: Path | None
) -> dict[str, object]:
    workspace = workspace_root_for(governing) if governing is not None else None
    matched = matching_overrides(config, rel_posix)
    applied: list[str] = []
    origins: list[str] = []
    for entry in matched:
        origin = "workspace" if entry.base else "package"
        for glob in entry.globs:
            applied.append(glob)
            origins.append(origin)
    return {
        "governing": str(governing) if governing is not None else None,
        "workspace": str(workspace / CONFIG_FILENAME) if workspace is not None else None,
        "overrides_applied": applied,
        "override_origins": origins,
    }


# [L3] `config show <path>` Header: The Governing File, Then Inherits And Overrides Lines When Set
def format_path_header(payload: dict[str, object]) -> str:
    governing = payload["governing"] or "defaults: no topdown.toml found"
    lines = [f"governed by: {governing}"]
    if payload["workspace"]:
        lines.append(f"inherits: {payload['workspace']}")
    applied = payload["overrides_applied"]
    if isinstance(applied, list) and applied:
        origins = list(payload["override_origins"])  # type: ignore[call-overload]
        tagged = [f"{glob} ({origin})" for glob, origin in zip(applied, origins, strict=True)]
        lines.append(f"overrides: {', '.join(tagged)}")
    return "\n".join(lines)


# [L1] Apply One Mutation To topdown.toml (Unknown Rule/Key Exits 2 Without Writing)
def edit_config(action: str, key: str, value: str | None, *, config_path: Path | None) -> int:
    target = config_path or find_config_path(Path.cwd()) or Path.cwd() / CONFIG_FILENAME
    try:
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
    except (OSError, UnicodeDecodeError) as exc:
        print(f"Cannot read {target}: {exc}", file=sys.stderr)
        return 2
    updated, error = mutate_rule_config(current, action=action, key=key, value=value)
    if updated is None:
        print(error or "Config update failed.", file=sys.stderr)
        return 2
    if updated != current:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(updated, encoding="utf-8")
    print(f"topdown config {action} {key}{f' {value}' if value else ''}: {target}")
    return 0


# [L3] JSON-Ready Snapshot Of The Effective Config
def config_payload(config: TopdownConfig, source: Path | None) -> dict[str, object]:
    thresholds = asdict(config.thresholds)
    thresholds.update(band_payload(config.thresholds.bands))
    return {
        "config_path": str(source) if source is not None else None,
        "root": config.root_posix,
        "rules": dict(config.rules.overrides),
        "thresholds": thresholds,
        "boundaries": asdict(config.boundaries),
        "hook": asdict(config.hook),
        "exclude_dirs": list(config.exclude_dirs),
        "order": config.order,
    }


# [L3] Human-Readable Rendering Of config_payload
def format_config_text(payload: dict[str, object]) -> str:
    lines = [f"Topdown config ({payload['config_path'] or 'defaults: no topdown.toml found'})"]
    for section in ("rules", "thresholds", "boundaries", "hook"):
        table = payload[section]
        note = "  (none set: every rule is ON)" if section == "rules" and not table else ""
        lines.append(f"[{section}]{note}")
        if isinstance(table, dict):
            lines.extend(f"  {name} = {json.dumps(setting)}" for name, setting in table.items())
    lines.append(f"exclude_dirs = {json.dumps(payload['exclude_dirs'])}")
    lines.append(f"order = {json.dumps(payload['order'])}")
    return "\n".join(lines)
