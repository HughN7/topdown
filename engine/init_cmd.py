"""Non-destructive onboarding command (`topdown init`) for Topdown repositories."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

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

EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "typescript",
    ".jsx": "typescript",
    ".mjs": "typescript",
    ".cjs": "typescript",
    ".rs": "rust",
    ".swift": "swift",
    ".go": "go",
}

LANG_PACK_PATHS: dict[str, str] = {
    "python": "languages/python.md",
    "typescript": "languages/typescript.md",
    "rust": "languages/rust.md",
    "swift": "languages/swift.md",
}

AGENT_MARKER_PATHS = ("AGENTS.md", "CLAUDE.md", ".cursor", ".claude", ".github/workflows")
OPTIONAL_EXCLUDE_CANDIDATES = ("generated", "migrations", "dist", "build")
SVELTE_STATE_SUFFIXES = (".svelte.ts", ".svelte.js")
FRONTEND_UI_SUFFIXES = frozenset({".tsx", ".jsx"})
SVELTE_STATE_ZONE = "zones/svelte-state.md"
FRONTEND_UI_ZONE = "zones/frontend-ui.md"
SVELTE_SCRIPT_NOTE = (
    "Svelte script-only analysis inspects <script> and <script module> blocks "
    "(markup/CSS/runes are excluded)."
)


@dataclass(frozen=True)
class InitOptions:
    target_dir: Path
    dry_run: bool = False
    force: bool = False
    as_json: bool = False


@dataclass(frozen=True)
class RepoScan:
    root_dir: Path
    languages: tuple[str, ...]
    frameworks: tuple[str, ...]
    recommended_zones: tuple[str, ...]
    existing_agent_files: tuple[str, ...]
    suggested_excludes: tuple[str, ...]


# [L0]
def run_init_cli(raw_args: list[str]) -> int:
    options = parse_init_args(raw_args)
    if options is None:
        print("Usage: topdown init [dir] [--dry-run] [--force] [--json]", file=sys.stderr)
        return 2
    if not options.target_dir.exists() or not options.target_dir.is_dir():
        print(f"Directory not found: {options.target_dir}", file=sys.stderr)
        return 2
    root_dir = options.target_dir.resolve()
    scan = scan_repo_layout(root_dir)
    toml_path = root_dir / "topdown.toml"
    toml_content = build_starter_toml(scan.suggested_excludes)
    toml_status = apply_starter_toml(toml_path, toml_content, dry_run=options.dry_run, force=options.force)
    manifest = build_init_manifest(scan, toml_status)
    if options.as_json:
        print(json.dumps(manifest, indent=2))
    else:
        print(format_init_text(manifest))
    return 0


# [L3]
def parse_init_args(raw_args: list[str]) -> InitOptions | None:
    dry_run = False
    force = False
    as_json = False
    positional: list[str] = []
    for token in raw_args:
        if token == "--dry-run":
            dry_run = True
        elif token == "--force":
            force = True
        elif token == "--json":
            as_json = True
        elif token.startswith("-"):
            return None
        else:
            positional.append(token)
    if len(positional) > 1:
        return None
    target_dir = Path(positional[0]) if positional else Path(".")
    return InitOptions(target_dir=target_dir, dry_run=dry_run, force=force, as_json=as_json)


# [L1]
def scan_repo_layout(root_dir: Path) -> RepoScan:
    found_langs: set[str] = set()
    found_frameworks: set[str] = set()
    has_frontend_ui = False
    for path in root_dir.rglob("*"):
        if not path.is_file() or path.name.lower().endswith(".d.ts"):
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root_dir).parts):
            continue
        lang, framework, is_frontend_ui = classify_source_path(path)
        if lang is not None:
            found_langs.add(lang)
        if framework is not None:
            found_frameworks.add(framework)
        has_frontend_ui = has_frontend_ui or is_frontend_ui
    zones: list[str] = []
    if "svelte" in found_frameworks:
        zones.extend((SVELTE_STATE_ZONE, FRONTEND_UI_ZONE))
    elif has_frontend_ui:
        zones.append(FRONTEND_UI_ZONE)
    agent_files = tuple(marker for marker in AGENT_MARKER_PATHS if (root_dir / marker).exists())
    excludes = tuple(name for name in OPTIONAL_EXCLUDE_CANDIDATES if (root_dir / name).is_dir())
    return RepoScan(
        root_dir=root_dir,
        languages=tuple(sorted(found_langs)),
        frameworks=tuple(sorted(found_frameworks)),
        recommended_zones=tuple(zones),
        existing_agent_files=agent_files,
        suggested_excludes=excludes,
    )


# [L3]
def classify_source_path(path: Path) -> tuple[str | None, str | None, bool]:
    lower_name = path.name.lower()
    suffix = path.suffix.lower()
    if lower_name.endswith(SVELTE_STATE_SUFFIXES) or suffix == ".svelte":
        return "typescript", "svelte", True
    return EXT_TO_LANG.get(suffix), None, suffix in FRONTEND_UI_SUFFIXES


# [L3]
def build_starter_toml(exclude_dirs: tuple[str, ...]) -> str:
    exclude_literal = ", ".join(f'"{entry}"' for entry in exclude_dirs)
    return (
        "# Topdown repository configuration (all boundary checks are strictly opt-in).\n"
        "# Use bare directory prefixes relative to this file (do not append /** globs).\n\n"
        f"exclude_dirs = [{exclude_literal}]\n"
        "# require_tier_tags = true\n\n"
        "[boundaries]\n"
        '# pure_dirs = ["src/domain"]\n'
        '# shell_dirs = ["src/adapters", "prototypes"]\n'
    )


# [L3]
def apply_starter_toml(toml_path: Path, content: str, *, dry_run: bool, force: bool) -> str:
    existed = toml_path.exists()
    if existed and not force:
        return "exists (kept; pass --force to overwrite)"
    if dry_run:
        return "would_overwrite" if existed else "would_create"
    toml_path.write_text(content, encoding="utf-8")
    return "overwritten" if existed else "created"


# [L3]
def build_init_manifest(scan: RepoScan, toml_status: str) -> dict[str, object]:
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    packs = ["core/base.md", *lang_packs, *scan.recommended_zones]
    hook_snippet = {
        "hooks": {
            "PostToolUse": [
                {
                    "matcher": "Edit|Write|MultiEdit",
                    "hooks": [{"type": "command", "command": "python3 enforcement/run_hook.py"}],
                }
            ]
        }
    }
    hook_step = (
        "Wire enforcement/run_hook.py into your agent PostToolUse hook config (automatically routes .svelte edits to engine.cli)."
        if "svelte" in scan.frameworks
        else "Wire enforcement/run_hook.py into your agent PostToolUse hook config."
    )
    next_steps = [
        f"Add {', '.join(packs)} to AGENTS.md (or CLAUDE.md / .cursor/rules).",
        hook_step,
        "Optionally uncomment pure_dirs/shell_dirs in topdown.toml to enforce CANON-02 boundaries.",
        "Run `topdown --receipt <src>` on PRs for a deterministic verification summary.",
    ]
    if "svelte" in scan.frameworks:
        next_steps.append(SVELTE_SCRIPT_NOTE)
    return {
        "root": str(scan.root_dir),
        "detected_languages": list(scan.languages),
        "detected_frameworks": list(scan.frameworks),
        "recommended_zones": list(scan.recommended_zones),
        "recommended_packs": packs,
        "topdown_toml_status": toml_status,
        "existing_agent_files": list(scan.existing_agent_files),
        "hook_snippet": hook_snippet,
        "next_steps": next_steps,
    }


# [L3]
def format_init_text(manifest: dict[str, object]) -> str:
    langs = manifest["detected_languages"]
    frameworks = manifest.get("detected_frameworks")
    zones = manifest.get("recommended_zones")
    packs = manifest["recommended_packs"]
    existing = manifest["existing_agent_files"]
    next_steps = manifest["next_steps"]
    lang_str = ", ".join(langs) if isinstance(langs, list) and langs else "(none detected)"
    pack_str = ", ".join(packs) if isinstance(packs, list) else ""
    existing_str = ", ".join(existing) if isinstance(existing, list) and existing else "(none)"
    lines = [
        f"Topdown init ({manifest['root']})",
        f"  Detected languages:   {lang_str}",
    ]
    if isinstance(frameworks, list) and frameworks:
        lines.append(f"  Detected frameworks:  {', '.join(frameworks)}")
    if isinstance(zones, list) and zones:
        lines.append(f"  Recommended zones:    {', '.join(zones)}")
    lines.extend([
        f"  Recommended packs:    {pack_str}",
        f"  topdown.toml:         {manifest['topdown_toml_status']}",
        f"  Existing agent files: {existing_str}",
        "",
        "Next steps:",
    ])
    if isinstance(next_steps, list):
        lines.extend(f"  {idx}. {step}" for idx, step in enumerate(next_steps, start=1))
    return "\n".join(lines)
