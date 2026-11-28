"""`topdown init` output builders: starter topdown.toml, manifest, and text summary."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from topdown.core.config import THRESHOLD_DEFAULTS
from topdown.shell.init_scan import LANG_PACK_PATHS, RepoScan

SVELTE_SCRIPT_NOTE = (
    "Svelte script-only analysis inspects <script> and <script module> blocks "
    "(markup/CSS/runes are excluded)."
)
RULE_QUICK_REFERENCE = (
    '# "LLM-03" = false                 # opt out of a whole rule family',
    '# "CANON-03/escape-bag" = false    # opt out of one category',
    "# Rule families: CANON-01 CANON-02 CANON-03 CANON-05 CANON-08 LLM-02 LLM-03 LLM-05",
    "#                 LLM-06 LLM-07 LLM-08  (edit with: topdown config disable <RULE>)",
)
HOOK_SNIPPET: dict[str, object] = {
    "hooks": {
        "PostToolUse": [
            {
                "matcher": "Edit|Write|MultiEdit",
                "hooks": [{"type": "command", "command": "topdown hook"}],
            }
        ]
    }
}


@dataclass(frozen=True)
class StarterSettings:
    """Choices rendered into the starter topdown.toml."""

    exclude_dirs: tuple[str, ...] = ()
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    candidate_pure_dirs: tuple[str, ...] = ()
    candidate_shell_dirs: tuple[str, ...] = ()
    require_tier_tags: bool = True
    exhaustive_dirs: bool = True
    disabled_rules: tuple[str, ...] = ()


# [L2] Commented [rules] Quick Reference, Active [thresholds], And [boundaries]
def build_starter_toml(settings: StarterSettings) -> str:
    lines = [
        "# topdown.toml - all AST rules default ON; set any rule or category to false to opt out.",
        "# Use bare directory prefixes relative to this file (do not append /** globs).",
        "",
        f"exclude_dirs = {json.dumps(list(settings.exclude_dirs))}",
        "",
        "[rules]",
        *(f'"{rule}" = false' for rule in settings.disabled_rules),
        *RULE_QUICK_REFERENCE,
        "",
        "[thresholds]",
        *threshold_lines(settings),
        "",
        "[boundaries]",
        *boundary_lines(settings),
    ]
    return "\n".join(lines) + "\n"


# [L2] Manifest Dict (JSON Output And Text Summary Source)
def build_init_manifest(
    scan: RepoScan, toml_status: str, settings: StarterSettings
) -> dict[str, object]:
    packs = recommended_packs(scan)
    has_boundaries = bool(settings.pure_dirs or settings.shell_dirs)
    manifest: dict[str, object] = {
        "root": str(scan.root_dir),
        "detected_languages": list(scan.languages),
        "detected_frameworks": list(scan.frameworks),
        "recommended_zones": list(scan.recommended_zones),
        "recommended_packs": list(packs),
        "topdown_toml_status": toml_status,
        "existing_agent_files": list(scan.existing_agent_files),
        "suggested_verify_commands": list(scan.suggested_verify_commands),
        "boundaries": {
            "pure_dirs": list(settings.pure_dirs),
            "shell_dirs": list(settings.shell_dirs),
            "candidate_pure_dirs": list(scan.candidate_pure_dirs),
            "candidate_shell_dirs": list(scan.candidate_shell_dirs),
        },
        "hook_snippet": HOOK_SNIPPET,
        "next_steps": build_next_steps(scan, packs, has_boundaries),
    }
    return manifest


# [L3] Starter Pack List: Base + Language Packs + Zones
def recommended_packs(scan: RepoScan) -> tuple[str, ...]:
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    return ("core/base.md", *lang_packs, *scan.recommended_zones)


# [L3] Next Steps (Never References enforcement/run_hook.py)
def build_next_steps(scan: RepoScan, packs: tuple[str, ...], has_boundaries: bool) -> list[str]:
    steps = [
        f"Add {', '.join(packs)} to AGENTS.md (or CLAUDE.md / .cursor/rules), "
        "or let `topdown init --write-agents` manage the block.",
        "Run `topdown setup` to wire the PostToolUse hook (`topdown hook`) and the bundled "
        "skills (topdown, topdown-review, topdown-refactor) into your agent harness.",
        "Tune rules with `topdown config show`, `topdown config disable <RULE>`, or "
        "`topdown config set <key> <value>` (all rules are ON by default).",
        "Run `topdown --receipt <src>` on PRs for a deterministic verification summary.",
    ]
    if not has_boundaries:
        steps.insert(
            3,
            "Set pure_dirs/shell_dirs in topdown.toml (or `topdown config set pure_dirs a,b`) "
            "to enforce CANON-02 boundaries.",
        )
    if "svelte" in scan.frameworks:
        steps.append(SVELTE_SCRIPT_NOTE)
    return steps


# [L3] Write The Starter Config Unless One Exists (Overwrite Only With force)
def apply_starter_toml(toml_path: Path, content: str, *, dry_run: bool, force: bool) -> str:
    existed = toml_path.exists()
    if existed and not force:
        return "exists (kept; pass --force to overwrite)"
    if dry_run:
        return "would_overwrite" if existed else "would_create"
    toml_path.write_text(content, encoding="utf-8")
    return "overwritten" if existed else "created"


# [L3] Active [thresholds] Lines From The Shared Defaults
def threshold_lines(settings: StarterSettings) -> list[str]:
    values = {**THRESHOLD_DEFAULTS, "require_tier_tags": settings.require_tier_tags}
    return [f"{name} = {json.dumps(value)}" for name, value in values.items()]


# [L3] Active Boundaries When Chosen; Otherwise Commented Candidates
def boundary_lines(settings: StarterSettings) -> list[str]:
    if settings.pure_dirs or settings.shell_dirs:
        return [
            f"pure_dirs = {json.dumps(list(settings.pure_dirs))}",
            f"shell_dirs = {json.dumps(list(settings.shell_dirs))}",
            f"exhaustive_dirs = {json.dumps(settings.exhaustive_dirs)}",
            "use_default_io_imports = true",
            "extra_io_imports = []",
        ]
    pure = json.dumps(list(settings.candidate_pure_dirs) or ["src/domain"])
    shell = json.dumps(list(settings.candidate_shell_dirs) or ["src/adapters"])
    return [
        f"# pure_dirs = {pure}      # candidates detected; confirm before enabling",
        f"# shell_dirs = {shell}",
        "# exhaustive_dirs = true  # defaults to true once pure_dirs or shell_dirs is set",
        "use_default_io_imports = true",
        "extra_io_imports = []",
    ]


# [L3] Human-Readable Summary Of An Init Manifest
def format_init_text(manifest: dict[str, object]) -> str:
    lines = [f"Topdown init ({manifest['root']})"]
    rows = (
        ("Detected languages", manifest.get("detected_languages"), "(none detected)"),
        ("Detected frameworks", manifest.get("detected_frameworks"), ""),
        ("Recommended zones", manifest.get("recommended_zones"), ""),
        ("Recommended packs", manifest.get("recommended_packs"), ""),
    )
    for label, value, empty in rows:
        text = ", ".join(map(str, value)) if isinstance(value, list) and value else empty
        if text:
            lines.append(f"  {label + ':':<22}{text}")
    lines.append(f"  {'topdown.toml:':<22}{manifest['topdown_toml_status']}")
    if isinstance(manifest.get("agents_md_status"), str):
        doc_label = str(manifest.get("agents_md_file") or "AGENTS.md")
        lines.append(f"  {doc_label + ':':<22}{manifest['agents_md_status']}")
    verify = manifest.get("suggested_verify_commands")
    if isinstance(verify, list) and verify:
        lines.append(f"  {'Suggested verify:':<22}{'; '.join(map(str, verify))}")
    lines.extend(["", "Next steps:"])
    steps = manifest.get("next_steps")
    step_items = steps if isinstance(steps, list) else []
    lines.extend(f"  {idx}. {step}" for idx, step in enumerate(step_items, start=1))
    return "\n".join(lines)
