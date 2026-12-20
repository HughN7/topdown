"""Bundled rule-pack and skill asset resolution (wheel `topdown/_assets` or source checkout)."""

from __future__ import annotations

import json
import sys
from pathlib import Path, PurePosixPath

from topdown.core.report.schema import SCHEMA_VERSION
from topdown.core.rule_table import RULE_TABLE, format_rule_line, rule_row_dicts
from topdown.core.skill_links import relink_reference

ASSET_GROUPS: tuple[str, ...] = ("core", "languages", "zones", "guides", "skills")
RULE_PACK_GROUPS: tuple[str, ...] = ("core", "languages", "zones", "guides")
RULE_PACK_PREFIXES: tuple[str, ...] = tuple(f"{group}/" for group in RULE_PACK_GROUPS)
DIGEST_ASSET = "core/digest.md"
DIGEST_MAX_LINES = 12
SKILL_NAMES: tuple[str, ...] = ("topdown", "topdown-review", "topdown-refactor")
# Skills only a person can start (`disable-model-invocation: true`), mapped to the harnesses
# that can hide a skill from the model. Every other harness installs nothing for them.
HUMAN_ONLY_SKILL_AGENTS: dict[str, tuple[str, ...]] = {"topdown-audit": ("claude", "opencode")}


# [entry]
def run_rules_cli(raw_args: list[str]) -> int:
    if "--digest" in raw_args:
        return run_digest_cli(raw_args)
    if "--max-lines" in raw_args or any(arg.startswith("--max-lines=") for arg in raw_args):
        print("--max-lines requires --digest", file=sys.stderr)
        return 2
    if "--table" in raw_args:
        return run_rule_table_cli(raw_args)
    parsed = parse_rules_args(raw_args)
    if parsed is None:
        print(
            "Usage: topdown rules [--list | --table [--json] | --digest [--max-lines N]] "
            "[<pack> ...]",
            file=sys.stderr,
        )
        return 2
    list_mode, pack_args = parsed
    if list_mode:
        pack_paths = [
            asset_path
            for asset_path in list_asset_files()
            if asset_path.startswith(RULE_PACK_PREFIXES)
        ]
        if pack_paths:
            print("\n".join(pack_paths))
        return 0
    try:
        resolved_paths = collect_rule_pack_paths(pack_args) if pack_args else ("core/base.md",)
        contents = [read_asset_text(rel_path).rstrip("\n") for rel_path in resolved_paths]
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print("\n---\n".join(contents))
    return 0


# `topdown rules --digest [--max-lines N]`: the short always-on style digest (core/digest.md)
def run_digest_cli(raw_args: list[str]) -> int:
    max_lines, err = parse_digest_args(raw_args)
    if err is not None:
        print(err, file=sys.stderr)
        return 2
    try:
        print(truncate_digest(read_asset_text(DIGEST_ASSET), max_lines))
    except (FileNotFoundError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


# `topdown rules --table [--json]`: one line per rule-table row, or the rows in a JSON envelope
def run_rule_table_cli(raw_args: list[str]) -> int:
    flags = set(raw_args)
    if flags not in ({"--table"}, {"--table", "--json"}):
        print("Usage: topdown rules --table [--json]", file=sys.stderr)
        return 2
    if "--json" in flags:
        payload = {"schema_version": SCHEMA_VERSION, "rules": rule_row_dicts(RULE_TABLE)}
        print(json.dumps(payload, indent=2))
        return 0
    print("\n".join(format_rule_line(row) for row in RULE_TABLE))
    return 0


# [entry]
def copy_skill_bundle(skill_name: str, skills_parent_dir: Path, *, dry_run: bool = False) -> str:
    if skill_name not in (*SKILL_NAMES, *HUMAN_ONLY_SKILL_AGENTS):
        raise ValueError(f"Unknown Topdown skill: {skill_name}")
    desired_files = build_skill_file_map(skill_name)
    return sync_skill_files(skills_parent_dir / skill_name, desired_files, dry_run=dry_run)


# Skill Folders A Harness Gets: The Shared Set, Plus Any Human-Only Skill It Can Hide
def skill_names_for_agent(agent: str) -> tuple[str, ...]:
    human_only = tuple(name for name, agents in HUMAN_ONLY_SKILL_AGENTS.items() if agent in agents)
    return (*SKILL_NAMES, *human_only)


def collect_rule_pack_paths(pack_args: tuple[str, ...]) -> tuple[str, ...]:
    available_packs = tuple(
        asset_path for asset_path in list_asset_files() if asset_path.startswith(RULE_PACK_PREFIXES)
    )
    return tuple(resolve_rule_pack_path(pack_arg, available_packs) for pack_arg in pack_args)


def build_skill_file_map(skill_name: str) -> dict[str, str]:
    file_map: dict[str, str] = {"SKILL.md": read_asset_text(f"skills/{skill_name}/SKILL.md")}
    if skill_name != "topdown":
        return file_map
    reference_paths = [
        rel_path
        for rel_path in list_asset_files()
        if rel_path.startswith(RULE_PACK_PREFIXES) and rel_path.endswith(".md")
    ]
    references = frozenset(reference_paths)
    for rel_path in reference_paths:
        file_map[f"references/{rel_path}"] = relink_reference(
            read_asset_text(rel_path), rel_path, references=references, skills=SKILL_NAMES
        )
    return file_map


def list_asset_files(prefix: str = "") -> tuple[str, ...]:
    norm_prefix = validate_rel_asset_path(prefix) if prefix else ""
    assets_root = resolve_assets_root()
    collected: list[str] = []
    for group_name in ASSET_GROUPS:
        group_dir = assets_root / group_name
        if not group_dir.is_dir():
            continue
        group_files = [
            file_path.relative_to(assets_root).as_posix()
            for file_path in group_dir.rglob("*")
            if file_path.is_file() and "__pycache__" not in file_path.parts
        ]
        collected.extend(
            rel_posix
            for rel_posix in group_files
            if not norm_prefix
            or rel_posix == norm_prefix
            or rel_posix.startswith(f"{norm_prefix}/")
        )
    return tuple(sorted(collected))


def read_asset_text(rel_path: str) -> str:
    norm_rel = validate_rel_asset_path(rel_path)
    assets_root = resolve_assets_root().resolve()
    target_path = (assets_root / norm_rel).resolve()
    if not target_path.is_relative_to(assets_root):
        raise ValueError(f"Asset path escapes assets root: {rel_path}")
    if not target_path.is_file():
        raise FileNotFoundError(f"Asset not found: {norm_rel}")
    return target_path.read_text(encoding="utf-8")


def resolve_rule_pack_path(pack_arg: str, available_packs: tuple[str, ...]) -> str:
    norm_arg = validate_rel_asset_path(pack_arg)
    available_set = frozenset(available_packs)
    if "/" in norm_arg:
        candidate = norm_arg if norm_arg in available_set else f"{norm_arg}.md"
        if candidate in available_set:
            return candidate
        raise ValueError(f"Unknown rule pack: {pack_arg}")
    stem = norm_arg[:-3] if norm_arg.endswith(".md") else norm_arg
    for group_name in RULE_PACK_GROUPS:
        candidate = f"{group_name}/{stem}.md"
        if candidate in available_set:
            return candidate
    raise ValueError(f"Unknown rule pack: {pack_arg}")


def parse_digest_args(raw_args: list[str]) -> tuple[int | None, str | None]:
    max_lines: int | None = None
    saw_digest = False
    index = 0
    while index < len(raw_args):
        token = raw_args[index]
        if token == "--digest" and not saw_digest:
            saw_digest = True
            index += 1
            continue
        parsed_value, step, err = _consume_max_lines(
            raw_args, index, already_set=max_lines is not None
        )
        if err is not None:
            return None, err
        max_lines = parsed_value
        index += step
    if not saw_digest:
        return None, "Usage: topdown rules --digest [--max-lines N]"
    return max_lines, None


def _consume_max_lines(
    raw_args: list[str], index: int, *, already_set: bool
) -> tuple[int | None, int, str | None]:
    token = raw_args[index]
    if token == "--max-lines" and not already_set and index + 1 < len(raw_args):
        raw_value, step = raw_args[index + 1], 2
    elif token.startswith("--max-lines=") and not already_set:
        raw_value, step = token.split("=", 1)[1], 1
    else:
        return None, 0, "Usage: topdown rules --digest [--max-lines N]"
    try:
        parsed = int(raw_value)
    except ValueError:
        return None, step, f"Invalid --max-lines value: {raw_value} (expected integer >= 1)"
    if parsed < 1:
        return None, step, f"Invalid --max-lines value: {parsed} (expected integer >= 1)"
    return parsed, step, None


def truncate_digest(text: str, max_lines: int | None) -> str:
    stripped = text.rstrip("\n")
    if max_lines is None:
        return stripped
    lines = stripped.splitlines()
    if len(lines) <= max_lines:
        return stripped
    if max_lines == 1:
        return lines[0]
    heading = lines[0]
    rules = lines[1:]
    keep_count = max_lines - 2
    omitted = len(rules) - keep_count
    footer = f"(+{omitted} more rules omitted — run `topdown rules` for full list)"
    return "\n".join([heading, *rules[:keep_count], footer])


def parse_rules_args(raw_args: list[str]) -> tuple[bool, tuple[str, ...]] | None:
    list_mode = False
    packs: list[str] = []
    for token in raw_args:
        if token == "--list":
            list_mode = True
        elif token.startswith("-"):
            return None
        else:
            packs.append(token)
    if list_mode and packs:
        return None
    return list_mode, tuple(packs)


def sync_skill_files(dest_dir: Path, desired_files: dict[str, str], *, dry_run: bool) -> str:
    has_existing = (dest_dir / "SKILL.md").is_file()
    pending_writes: list[tuple[Path, str]] = []
    for rel_file, expected_text in desired_files.items():
        target_file = dest_dir / rel_file
        existing_text = target_file.read_text(encoding="utf-8") if target_file.is_file() else None
        if existing_text != expected_text:
            pending_writes.append((target_file, expected_text))
    if not pending_writes:
        return "unchanged"
    if dry_run:
        return "would_update" if has_existing else "would_install"
    for target_file, expected_text in pending_writes:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_text(expected_text, encoding="utf-8")
    return "updated" if has_existing else "installed"


def resolve_assets_root() -> Path:
    package_dir = Path(__file__).resolve().parent.parent
    bundled_dir = package_dir / "_assets"
    if (bundled_dir / "core" / "base.md").is_file():
        return bundled_dir
    return package_dir.parent


def validate_rel_asset_path(rel_path: str) -> str:
    raw_path = rel_path.strip()
    if not raw_path or "\\" in raw_path or raw_path.startswith("/"):
        raise ValueError(f"Invalid relative asset path: {rel_path!r}")
    if PurePosixPath(raw_path).is_absolute() or Path(raw_path).is_absolute():
        raise ValueError(f"Absolute asset path not allowed: {rel_path!r}")
    cleaned = raw_path.rstrip("/")
    parts = PurePosixPath(cleaned).parts
    if not parts or ":" in parts[0] or any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"Path traversal not allowed in asset path: {rel_path!r}")
    return "/".join(parts)
