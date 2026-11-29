"""`topdown init` output builders: starter topdown.toml, manifest, and text summary."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from topdown.core.config import THRESHOLD_DEFAULTS
from topdown.core.report.level_proposal import findings_per_kloc
from topdown.shell.init_scan import LANG_PACK_PATHS, FindingScan, RepoScan, proposed_levels

TEST_DIRS_SHOWN = 3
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
    rule_levels: tuple[tuple[str, str], ...] = ()


# [L2] Commented [rules] Quick Reference, Accepted Levels, Active [thresholds], And [boundaries]
def build_starter_toml(settings: StarterSettings) -> str:
    lines = [
        "# topdown.toml - all AST rules default ON; set any rule or category to false to opt out.",
        "# Use bare directory prefixes relative to this file (do not append /** globs).",
        "",
        f"exclude_dirs = {json.dumps(list(settings.exclude_dirs))}",
        "",
        "[rules]",
        *(f'"{key}" = "{level}"' for key, level in settings.rule_levels),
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
        "scan": scan_manifest(scan.findings),
        "proposed_levels": proposal_rows(scan),
    }
    return manifest


# [L3] Scan Counts For The Manifest (Files, Test-Classified Files, Their Dirs, Code kloc)
def scan_manifest(findings: FindingScan) -> dict[str, object]:
    return {
        "files": findings.file_count,
        "test_files": findings.test_file_count,
        "test_dirs": list(findings.test_dirs),
        "kloc": round(findings.kloc, 1),
    }


# [L3] Proposed Level And Findings Per kloc For Each Proposed Rule Key
def proposal_rows(scan: RepoScan) -> dict[str, dict[str, object]]:
    findings = scan.findings
    return {
        key: {
            "level": level,
            "per_kloc": round(findings_per_kloc(findings.counts.get(key, 0), findings.kloc), 1),
        }
        for key, level in proposed_levels(scan).items()
    }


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


# [L0] Human-Readable Summary Of An Init Manifest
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
    lines.extend(scan_text_lines(manifest))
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


# [L1] "Scan:" Summary Line And One Line Per Proposed Rule Level (Empty For Manifests Without Scan)
def scan_text_lines(manifest: dict[str, object]) -> list[str]:
    scan = manifest.get("scan")
    proposals = manifest.get("proposed_levels")
    if not isinstance(scan, dict) or not isinstance(proposals, dict):
        return []
    lines = [f"  Scan: {scan_summary_text(scan)}"]
    if proposals:
        lines.append("  Proposed rule levels (accepted by --yes or the prompt):")
    for key, row in proposals.items():
        lines.append(f'    "{key}" = "{row["level"]}"  # {row["per_kloc"]}/kloc in this repo')
    return lines


# [L2] "<n> files (<t> treated as tests in <dirs>), <k> kloc" From A scan Manifest Entry
def scan_summary_text(scan: dict[str, object]) -> str:
    test_files = scan.get("test_files", 0)
    test_dirs = scan.get("test_dirs")
    dirs = test_dirs if isinstance(test_dirs, list) else []
    where = f" in {_dirs_text(dirs)}" if test_files and dirs else ""
    return (
        f"{scan.get('files', 0)} files ({test_files} treated as tests{where}), "
        f"{scan.get('kloc', 0.0)} kloc"
    )


# [L3] At Most TEST_DIRS_SHOWN Test Directories Named, The Rest Counted
def _dirs_text(dirs: list[object]) -> str:
    shown = ", ".join(map(str, dirs[:TEST_DIRS_SHOWN]))
    extra = len(dirs) - TEST_DIRS_SHOWN
    return f"{shown} +{extra} more" if extra > 0 else shown
