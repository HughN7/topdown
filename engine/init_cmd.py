"""Non-destructive onboarding command (`topdown init`) for Topdown repositories."""

from __future__ import annotations

import json
import re
import sys
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "target", "__pycache__",
    "dist", "build", ".build", ".svelte-kit", ".next", ".claude", ".cursor", ".codex",
})

INIT_USAGE = (
    "Usage: topdown init [dir] [--dry-run] [--force] [--json] "
    "[--interactive] [--yes] [--write-agents] [--agents-file <name>] "
    "[--scope local|global] [--agent <name>] [--no-hooks] [--no-skills] [--home <dir>]"
)
INIT_BOOL_FLAGS = frozenset({
    "--dry-run", "--force", "--json", "--interactive", "--yes", "--write-agents", "--no-hooks", "--no-skills",
})
INIT_VALUE_FLAGS = frozenset({"--scope", "--home", "--agents-file", "--agent"})

EXT_TO_LANG: dict[str, str] = {
    ".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript",
    ".jsx": "typescript", ".mjs": "typescript", ".cjs": "typescript", ".rs": "rust",
    ".swift": "swift", ".go": "go",
}

LANG_PACK_PATHS: dict[str, str] = {
    "python": "languages/python.md", "typescript": "languages/typescript.md",
    "rust": "languages/rust.md", "swift": "languages/swift.md",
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
NODE_VERIFY_SCRIPT_KEYS = ("check", "typecheck", "lint", "test", "build")
VITEST_COMMAND_PATTERN = re.compile(r"\bvitest\b")


@dataclass(frozen=True)
class InitOptions:
    target_dir: Path
    dry_run: bool = False
    force: bool = False
    as_json: bool = False
    interactive: bool = False
    yes: bool = False
    write_agents: bool = False
    agents_file: str | None = None
    scope: str | None = None
    agents: tuple[str, ...] = ()
    install_hooks: bool = True
    install_skills: bool = True
    home_dir: Path | None = None


@dataclass(frozen=True)
class RepoScan:
    root_dir: Path
    languages: tuple[str, ...]
    frameworks: tuple[str, ...]
    recommended_zones: tuple[str, ...]
    existing_agent_files: tuple[str, ...]
    suggested_excludes: tuple[str, ...]
    suggested_verify_commands: tuple[str, ...] = ()


# [L0]
def run_init_cli(raw_args: list[str]) -> int:
    from engine.prompts import is_interactive_tty

    options, parse_err = parse_init_args(raw_args)
    if parse_err is not None or options is None:
        print(parse_err or INIT_USAGE, file=sys.stderr)
        return 2
    if not options.target_dir.exists() or not options.target_dir.is_dir():
        print(f"Directory not found: {options.target_dir}", file=sys.stderr)
        return 2
    root_dir = options.target_dir.resolve()
    scan = scan_repo_layout(root_dir)
    has_noninteractive_apply = (
        options.yes or options.write_agents or bool(options.agents) or (options.scope is not None)
    )
    agents_path = resolve_agents_doc_path(root_dir, options.agents_file)
    if has_noninteractive_apply:
        return run_init_apply_mode(options, scan, agents_path)
    if options.interactive or (is_interactive_tty() and not options.as_json):
        return run_init_interactive_mode(options, scan, agents_path)
    toml_path = root_dir / "topdown.toml"
    starter_toml = build_starter_toml(scan.suggested_excludes)
    toml_status = apply_starter_toml(toml_path, starter_toml, dry_run=options.dry_run, force=options.force)
    manifest = build_init_manifest(scan, toml_status)
    print(json.dumps(manifest, indent=2) if options.as_json else format_init_text(manifest))
    return 0


# [L1]
def run_init_apply_mode(options: InitOptions, scan: RepoScan, agents_path: Path) -> int:
    from engine.managed_docs import upsert_managed_agents_block
    from engine.setup_cmd import SetupOptions, detect_harnesses, execute_setup, resolve_home_dir

    has_setup_target = options.yes or bool(options.agents) or (options.scope is not None)
    if has_setup_target and not options.install_hooks and not options.install_skills:
        print("Cannot combine --no-hooks and --no-skills: nothing to do.", file=sys.stderr)
        return 2
    toml_path = scan.root_dir / "topdown.toml"
    block, packs = build_repo_managed_block(scan, toml_path, force=options.force)
    should_write_agents = options.write_agents or options.yes
    if should_write_agents:
        try:
            upsert_managed_agents_block(agents_path, block, dry_run=True)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    home_dir = resolve_home_dir(options.home_dir)
    setup_opts: SetupOptions | None = None
    if has_setup_target:
        resolved_agents = options.agents or (detect_harnesses(scan.root_dir, home_dir) or ("antigravity",))
        setup_opts = SetupOptions(
            target_dir=scan.root_dir, scope=options.scope or "local", agents=resolved_agents,
            install_hooks=options.install_hooks, install_skills=options.install_skills,
            uninstall=False, dry_run=options.dry_run, yes=True, as_json=options.as_json, home_dir=home_dir,
        )
    if setup_opts is not None and not options.dry_run:
        _, pre_err = execute_setup(replace(setup_opts, dry_run=True), recommended_packs=packs)
        if pre_err is not None:
            print(pre_err, file=sys.stderr)
            return 2
    toml_status = apply_starter_toml(
        toml_path, build_starter_toml(scan.suggested_excludes), dry_run=options.dry_run, force=options.force
    )
    agents_status = upsert_managed_agents_block(agents_path, block, dry_run=options.dry_run) if should_write_agents else "skipped"
    setup_manifest: dict[str, object] | None = None
    if setup_opts is not None:
        setup_manifest, setup_err = execute_setup(setup_opts, recommended_packs=packs)
        if setup_err is not None:
            print(setup_err, file=sys.stderr)
            return 2
    manifest = build_init_manifest(
        scan,
        toml_status,
        agents_status=agents_status,
        agents_file=options.agents_file or agents_path.name,
        setup_manifest=setup_manifest,
    )
    print(json.dumps(manifest, indent=2) if options.as_json else format_init_text(manifest))
    return 0


# [L1]
def run_init_interactive_mode(options: InitOptions, scan: RepoScan, agents_path: Path) -> int:
    if not options.install_hooks and not options.install_skills:
        print("Cannot combine --no-hooks and --no-skills when configuring harness setup.", file=sys.stderr)
        return 2
    from engine.harness_configs import format_setup_text
    from engine.managed_docs import upsert_managed_agents_block
    from engine.prompts import ask_confirm
    from engine.setup_cmd import SetupOptions, execute_setup, prompt_interactive_setup, resolve_home_dir

    toml_path = scan.root_dir / "topdown.toml"
    block, packs = build_repo_managed_block(scan, toml_path, force=options.force)
    toml_status = apply_starter_toml(
        toml_path, build_starter_toml(scan.suggested_excludes), dry_run=options.dry_run, force=options.force
    )
    print(format_init_text(build_init_manifest(scan, toml_status)))
    confirm_agents = ask_confirm("Update AGENTS.md/CLAUDE.md with compact Topdown rules block?", default=True)
    if confirm_agents is None:
        print("Setup cancelled; no further changes made.")
        return 0
    if confirm_agents:
        try:
            agents_status = upsert_managed_agents_block(agents_path, block, dry_run=options.dry_run)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(f"  {agents_path.name}: {agents_status}")
    confirm_setup = ask_confirm("Configure agent harness hooks and skills now?", default=True)
    if not confirm_setup:
        if confirm_setup is None:
            print("Setup cancelled; no further changes made.")
        return 0
    base_setup = SetupOptions(
        target_dir=scan.root_dir, scope=None, agents=(), install_hooks=options.install_hooks,
        install_skills=options.install_skills, uninstall=False, dry_run=options.dry_run, yes=False,
        as_json=False, home_dir=resolve_home_dir(options.home_dir),
    )
    chosen_setup = prompt_interactive_setup(base_setup, scan.root_dir)
    if chosen_setup is None:
        return 0
    setup_manifest, setup_err = execute_setup(chosen_setup, recommended_packs=packs)
    if setup_err is not None or setup_manifest is None:
        print(setup_err or "Setup failed.", file=sys.stderr)
        return 2
    print(format_setup_text(setup_manifest))
    print("Run 'topdown setup' anytime to add or switch local/global harnesses.")
    return 0


# [L2]
def parse_init_args(raw_args: list[str]) -> tuple[InitOptions | None, str | None]:
    from engine.harness_configs import parse_agent_tokens

    expanded = [
        part for token in raw_args
        for part in (token.split("=", 1) if token.startswith(("--scope=", "--agent=", "--home=", "--agents-file=")) else (token,))
    ]
    values: dict[str, list[str]] = {}
    flags: set[str] = set()
    positional: list[str] = []
    idx = 0
    while idx < len(expanded):
        token = expanded[idx]
        if token in INIT_VALUE_FLAGS and idx + 1 >= len(expanded):
            return None, INIT_USAGE
        if token in INIT_VALUE_FLAGS:
            values.setdefault(token, []).append(expanded[idx + 1])
            idx += 2
            continue
        if token in INIT_BOOL_FLAGS:
            flags.add(token)
            idx += 1
            continue
        if token.startswith("-"):
            return None, INIT_USAGE
        positional.append(token)
        idx += 1
    if len(positional) > 1:
        return None, INIT_USAGE
    scope = values["--scope"][-1] if "--scope" in values else None
    if scope is not None and scope not in {"local", "global"}:
        return None, f"Invalid --scope value: {scope}"
    parsed_agents: list[str] = []
    for raw_agent in values.get("--agent", []):
        tokens = parse_agent_tokens(raw_agent)
        if tokens is None:
            return None, f"Unsupported agent value: {raw_agent}"
        parsed_agents.extend(tokens)
    raw_home = values["--home"][-1] if "--home" in values else None
    if raw_home is not None and not raw_home.strip():
        return None, "Invalid --home value: path cannot be empty."
    raw_agents_file = values["--agents-file"][-1] if "--agents-file" in values else None
    if raw_agents_file is not None and not raw_agents_file.strip():
        return None, "Invalid --agents-file value: path cannot be empty."
    if "--interactive" in flags and "--json" in flags:
        return None, "Cannot combine --interactive and --json."
    return (
        InitOptions(
            target_dir=Path(positional[0]) if positional else Path("."),
            dry_run="--dry-run" in flags, force="--force" in flags, as_json="--json" in flags,
            interactive="--interactive" in flags, yes="--yes" in flags, write_agents="--write-agents" in flags,
            agents_file=raw_agents_file.strip() if raw_agents_file is not None else None,
            scope=scope, agents=tuple(dict.fromkeys(parsed_agents)),
            install_hooks="--no-hooks" not in flags, install_skills="--no-skills" not in flags,
            home_dir=Path(raw_home) if raw_home is not None else None,
        ),
        None,
    )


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
    verify_commands = discover_verify_commands(root_dir)
    return RepoScan(
        root_dir=root_dir,
        languages=tuple(sorted(found_langs)),
        frameworks=tuple(sorted(found_frameworks)),
        recommended_zones=tuple(zones),
        existing_agent_files=agent_files,
        suggested_excludes=excludes,
        suggested_verify_commands=verify_commands,
    )


# [L3]
def classify_source_path(path: Path) -> tuple[str | None, str | None, bool]:
    lower_name = path.name.lower()
    suffix = path.suffix.lower()
    if lower_name.endswith(SVELTE_STATE_SUFFIXES) or suffix == ".svelte":
        return "typescript", "svelte", True
    return EXT_TO_LANG.get(suffix), None, suffix in FRONTEND_UI_SUFFIXES


# [L2]
def discover_verify_commands(root_dir: Path) -> tuple[str, ...]:
    commands: list[str] = [
        *discover_python_verify_commands(root_dir),
        *discover_node_verify_commands(root_dir),
    ]
    if (root_dir / "Cargo.toml").is_file():
        commands.extend(("cargo test", "cargo clippy --all-targets"))
    return tuple(dict.fromkeys(commands))


# [L3]
def discover_python_verify_commands(root_dir: Path) -> tuple[str, ...]:
    pyproject_path = root_dir / "pyproject.toml"
    if not pyproject_path.is_file():
        return ()
    try:
        parsed = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return ()
    if not isinstance(parsed, dict):
        return ()
    raw_tool = parsed.get("tool")
    tool_table = raw_tool if isinstance(raw_tool, dict) else {}
    commands: list[str] = []
    if isinstance(tool_table.get("pytest"), dict):
        commands.append("pytest")
    elif (root_dir / "tests").is_dir():
        commands.append('python3 -m unittest discover -s tests -p "test_*.py"')
    if isinstance(tool_table.get("ruff"), dict):
        commands.append("ruff check .")
    return tuple(commands)


# [L3]
def discover_node_verify_commands(root_dir: Path) -> tuple[str, ...]:
    package_path = root_dir / "package.json"
    if not package_path.is_file():
        return ()
    try:
        parsed = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ()
    if not isinstance(parsed, dict):
        return ()
    raw_scripts = parsed.get("scripts")
    scripts = raw_scripts if isinstance(raw_scripts, dict) else {}
    commands: list[str] = []
    for key in NODE_VERIFY_SCRIPT_KEYS:
        script_cmd = scripts.get(key)
        if not isinstance(script_cmd, str) or not script_cmd.strip():
            continue
        commands.append(f"npm run {key}")
        vitest_match = VITEST_COMMAND_PATTERN.search(script_cmd) if key == "test" else None
        vitest_tokens = (
            re.split(r"&&|\|\||[;|&]", script_cmd[vitest_match.start() :], maxsplit=1)[0].split()
            if vitest_match is not None
            else []
        )
        if vitest_match is not None and not any(flag in vitest_tokens for flag in ("run", "--run", "--watch=false")):
            commands.append("vitest run")
    lint_cmd = scripts.get("lint")
    if not isinstance(lint_cmd, str) or not lint_cmd.strip():
        if (root_dir / ".oxlintrc.json").is_file():
            commands.append("npx oxlint .")
        elif (root_dir / "eslint.config.js").is_file() or (root_dir / "eslint.config.mjs").is_file():
            commands.append("npx eslint .")
    return tuple(commands)


# [L3]
def resolve_agents_doc_path(root_dir: Path, explicit_agents_file: str | None) -> Path:
    if explicit_agents_file:
        return root_dir / explicit_agents_file
    if (root_dir / "CLAUDE.md").is_file() and not (root_dir / "AGENTS.md").is_file():
        return root_dir / "CLAUDE.md"
    return root_dir / "AGENTS.md"


# [L3]
def build_repo_managed_block(scan: RepoScan, toml_path: Path, *, force: bool) -> tuple[str, tuple[str, ...]]:
    from engine.boundaries import load_boundary_config
    from engine.managed_docs import build_agents_managed_block

    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    packs = ("core/base.md", *lang_packs, *scan.recommended_zones)
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    if not force and toml_path.is_file():
        boundary_cfg, _ = load_boundary_config(scan.root_dir, toml_path)
        if boundary_cfg is not None:
            pure_dirs, shell_dirs = boundary_cfg.pure_dirs, boundary_cfg.shell_dirs
    block = build_agents_managed_block(
        languages=scan.languages, packs=packs, verify_commands=scan.suggested_verify_commands,
        pure_dirs=pure_dirs, shell_dirs=shell_dirs,
    )
    return block, packs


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
def build_init_manifest(
    scan: RepoScan, toml_status: str, *,
    agents_status: str | None = None, agents_file: str | None = None, setup_manifest: dict[str, object] | None = None,
) -> dict[str, object]:
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    packs = ["core/base.md", *lang_packs, *scan.recommended_zones]
    hook_snippet = {
        "hooks": {"PostToolUse": [{"matcher": "Edit|Write|MultiEdit", "hooks": [{"type": "command", "command": "topdown hook"}]}]}
    }
    svelte_note = " (automatically routes .svelte edits to engine.cli)" if "svelte" in scan.frameworks else ""
    hook_step = f"Wire enforcement/run_hook.py into your agent PostToolUse hook config{svelte_note}."
    next_steps = [
        f"Add {', '.join(packs)} to AGENTS.md (or CLAUDE.md / .cursor/rules).",
        hook_step,
        "Optionally uncomment pure_dirs/shell_dirs in topdown.toml to enforce CANON-02 boundaries.",
        "Run `topdown --receipt <src>` on PRs for a deterministic verification summary.",
    ]
    if "svelte" in scan.frameworks:
        next_steps.append(SVELTE_SCRIPT_NOTE)
    manifest: dict[str, object] = {
        "root": str(scan.root_dir), "detected_languages": list(scan.languages),
        "detected_frameworks": list(scan.frameworks), "recommended_zones": list(scan.recommended_zones),
        "recommended_packs": packs, "topdown_toml_status": toml_status,
        "existing_agent_files": list(scan.existing_agent_files),
        "suggested_verify_commands": list(scan.suggested_verify_commands),
        "hook_snippet": hook_snippet, "next_steps": next_steps,
    }
    if agents_status is not None:
        manifest["agents_md_status"] = agents_status
        if agents_file is not None:
            manifest["agents_md_file"] = agents_file
        manifest["setup"] = setup_manifest
    return manifest


# [L2]
def format_init_text(manifest: dict[str, object]) -> str:
    langs = manifest["detected_languages"]
    frameworks, zones = manifest.get("detected_frameworks"), manifest.get("recommended_zones")
    packs, existing = manifest["recommended_packs"], manifest["existing_agent_files"]
    verify_commands, next_steps = manifest.get("suggested_verify_commands"), manifest["next_steps"]
    lang_str = ", ".join(langs) if isinstance(langs, list) and langs else "(none detected)"
    pack_str = ", ".join(packs) if isinstance(packs, list) else ""
    existing_str = ", ".join(existing) if isinstance(existing, list) and existing else "(none)"
    lines = [f"Topdown init ({manifest['root']})", f"  Detected languages:   {lang_str}"]
    if isinstance(frameworks, list) and frameworks:
        lines.append(f"  Detected frameworks:  {', '.join(frameworks)}")
    if isinstance(zones, list) and zones:
        lines.append(f"  Recommended zones:    {', '.join(zones)}")
    lines.extend([
        f"  Recommended packs:    {pack_str}",
        f"  topdown.toml:         {manifest['topdown_toml_status']}",
        f"  Existing agent files: {existing_str}",
    ])
    if isinstance(manifest.get("agents_md_status"), str):
        doc_label = str(manifest.get("agents_md_file") or "AGENTS.md")
        lines.append(f"  {doc_label}:{' ' * max(1, 21 - len(doc_label))}{manifest['agents_md_status']}")
    if isinstance(verify_commands, list) and verify_commands:
        lines.append(f"  Suggested verify:     {'; '.join(verify_commands)}")
    lines.extend(["", "Next steps:"])
    if isinstance(next_steps, list):
        lines.extend(f"  {idx}. {step}" for idx, step in enumerate(next_steps, start=1))
    setup_manifest = manifest.get("setup")
    if isinstance(setup_manifest, dict):
        from engine.harness_configs import format_setup_text

        lines.extend(["", format_setup_text(setup_manifest)])
    return "\n".join(lines)
