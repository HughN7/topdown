"""Manifest-based verification and dead-code command discovery across 5 languages."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

NODE_VERIFY_SCRIPT_KEYS = ("check", "typecheck", "lint", "test", "build")
VITEST_COMMAND_PATTERN = re.compile(r"\bvitest\b")
KNIP_COMMAND_PATTERN = re.compile(r"\bknip\b")
KNIP_CONFIG_FILES = ("knip.json", "knip.jsonc", "knip.ts", "knip.config.ts")
PACKAGE_MANAGERS = ("npm", "pnpm", "yarn", "bun")
# Checked in this order; the first one found wins when packageManager does not name a manager.
LOCKFILE_MANAGERS = (
    ("package-lock.json", "npm"),
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("bun.lock", "bun"),
    ("bun.lockb", "bun"),
)
# Config files whose scripts or tasks feed verify commands; each one that is not read gets a note.
UNREAD_SUBJECTS = {"package.json": "scripts", "deno.json": "tasks", "deno.jsonc": "tasks"}
# Larger config files are not read at all (a huge file would be loaded whole into memory).
MAX_CONFIG_BYTES = 1024 * 1024


# [L0]
def discover_verify_commands(root_dir: Path) -> tuple[str, ...]:
    python_cmds, _ = discover_python_commands(root_dir)
    node_cmds, _ = discover_node_commands(root_dir)
    deno_cmds = discover_deno_commands(root_dir)
    rust_cmds, _ = discover_rust_commands(root_dir)
    swift_cmds, _ = discover_swift_commands(root_dir)
    go_cmds, _ = discover_go_commands(root_dir)
    all_cmds = (*python_cmds, *node_cmds, *deno_cmds, *rust_cmds, *swift_cmds, *go_cmds)
    return tuple(dict.fromkeys(all_cmds))


# [L0]
def discover_dead_code_commands(root_dir: Path) -> tuple[str, ...]:
    _, python_dead = discover_python_commands(root_dir)
    _, node_dead = discover_node_commands(root_dir)
    _, rust_dead = discover_rust_commands(root_dir)
    _, swift_dead = discover_swift_commands(root_dir)
    _, go_dead = discover_go_commands(root_dir)
    return tuple(dict.fromkeys((*python_dead, *node_dead, *rust_dead, *swift_dead, *go_dead)))


# [L0] Notes The Init And Setup Summaries Print: Lockfile Choices, And Config Files Not Read
def discover_verify_notes(root_dir: Path) -> tuple[str, ...]:
    notes = unread_notes(root_dir)
    if _read_json_object(root_dir, "package.json") is None:
        return notes
    return (*package_manager(root_dir)[1], *notes)


# [L1] One Note Per Config That Exists but Was Not Read, So Its Scripts Or Tasks Were Not Used
def unread_notes(root_dir: Path) -> tuple[str, ...]:
    return tuple(
        unread_note(name, subject)
        for name, subject in UNREAD_SUBJECTS.items()
        if (root_dir / name).is_file() and _read_json_object(root_dir, name) is None
    )


# [L3] The Note For One Unread Config; Only deno.jsonc Can Hold Comments, So Only It Says So
def unread_note(name: str, subject: str) -> str:
    if name == "deno.jsonc":
        reason = "comments, too large, or outside the project"
        return f"{name}: not read ({reason}); its {subject} were not read"
    reason = "could not be read as JSON (or is too large or outside the project)"
    return f"{name}: {reason}; its {subject} were not read"


# [L3]
def discover_python_commands(root_dir: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    pyproject_path = root_dir / "pyproject.toml"
    if not pyproject_path.is_file():
        return (), ()
    try:
        parsed = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return (), ()
    if not isinstance(parsed, dict):
        return (), ()
    raw_tool = parsed.get("tool")
    tool_table = raw_tool if isinstance(raw_tool, dict) else {}
    commands: list[str] = []
    dead_code: list[str] = []
    if isinstance(tool_table.get("pytest"), dict):
        commands.append("pytest")
    elif (root_dir / "tests").is_dir():
        commands.append('python3 -m unittest discover -s tests -p "test_*.py"')
    if isinstance(tool_table.get("ruff"), dict):
        commands.append("ruff check .")
    if isinstance(tool_table.get("vulture"), dict):
        commands.append("vulture .")
        dead_code.append("vulture .")
    return tuple(commands), tuple(dead_code)


# [L1]
def discover_node_commands(root_dir: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    parsed = _read_json_object(root_dir, "package.json")
    if parsed is None:
        return (), ()
    manager, _ = package_manager(root_dir)
    raw_scripts = parsed.get("scripts")
    scripts = raw_scripts if isinstance(raw_scripts, dict) else {}
    commands = [*node_script_commands(scripts, manager), *node_lint_fallback(root_dir, scripts)]
    knip_cmd = discover_node_knip_command(root_dir, parsed, scripts, manager)
    if knip_cmd is None:
        return tuple(commands), ()
    return (*commands, knip_cmd), (knip_cmd,)


# [L2] Package Manager Name (packageManager Field, Then Lockfile, Else npm) Plus Conflict Notes
def package_manager(root_dir: Path) -> tuple[str, tuple[str, ...]]:
    declared = _declared_manager(_read_json_object(root_dir, "package.json"))
    found = [(name, manager) for name, manager in LOCKFILE_MANAGERS if (root_dir / name).is_file()]
    notes = _manager_notes(found, declared)
    if declared is not None:
        return declared, notes
    if found:
        return found[0][1], notes
    return "npm", notes


# [L3] Only An Exact Allow-Listed Manager Name Counts; Anything Else Is Ignored
def _declared_manager(parsed: dict[str, object] | None) -> str | None:
    raw = parsed.get("packageManager") if parsed is not None else None
    if not isinstance(raw, str):
        return None
    name = raw.split("@", 1)[0]
    return name if name in PACKAGE_MANAGERS else None


# [L3] Notes For Several Lockfiles, And For A packageManager That Disagrees With A Lockfile
def _manager_notes(found: list[tuple[str, str]], declared: str | None) -> tuple[str, ...]:
    notes: list[str] = []
    if len(found) > 1:
        notes.append("several lockfiles: " + ", ".join(name for name, _ in found))
    mismatch = next((manager for _, manager in found if manager != declared), None)
    if declared is not None and mismatch is not None:
        notes.append(f"packageManager says {declared} but lockfile is {mismatch}")
    return tuple(notes)


# [L2]
def node_script_commands(scripts: dict[str, object], manager: str = "npm") -> list[str]:
    commands: list[str] = []
    for key in NODE_VERIFY_SCRIPT_KEYS:
        script_cmd = scripts.get(key)
        if not isinstance(script_cmd, str) or not script_cmd.strip():
            continue
        commands.append(run_script_command(manager, key))
        if key == "test" and needs_vitest_run(script_cmd):
            commands.append("vitest run")
    return commands


# [L1] Verify Tasks From deno.json (Or deno.jsonc When It Has No Comments) As `deno task <name>`
def discover_deno_commands(root_dir: Path) -> tuple[str, ...]:
    tasks = _deno_tasks(root_dir)
    return tuple(f"deno task {key}" for key in NODE_VERIFY_SCRIPT_KEYS if key in tasks)


# [L2] The tasks Map Of The First deno config found; JSONC with comments reads as no tasks
def _deno_tasks(root_dir: Path) -> dict[str, object]:
    for config_name in ("deno.json", "deno.jsonc"):
        if not (root_dir / config_name).is_file():
            continue
        parsed = _read_json_object(root_dir, config_name)
        raw_tasks = parsed.get("tasks") if parsed is not None else None
        return raw_tasks if isinstance(raw_tasks, dict) else {}
    return {}


# [L3]
def needs_vitest_run(script_cmd: str) -> bool:
    vitest_match = VITEST_COMMAND_PATTERN.search(script_cmd)
    if vitest_match is None:
        return False
    segment = re.split(r"&&|\|\||[;|&]", script_cmd[vitest_match.start() :], maxsplit=1)[0]
    return not any(flag in segment.split() for flag in ("run", "--run", "--watch=false"))


# [L3]
def node_lint_fallback(root_dir: Path, scripts: dict[str, object]) -> list[str]:
    lint_cmd = scripts.get("lint")
    if isinstance(lint_cmd, str) and lint_cmd.strip():
        return []
    if (root_dir / ".oxlintrc.json").is_file():
        return ["npx oxlint ."]
    has_eslint = any(
        (root_dir / config_name).is_file()
        for config_name in ("eslint.config.js", "eslint.config.mjs")
    )
    return ["npx eslint ."] if has_eslint else []


# [L2]
def discover_node_knip_command(
    root_dir: Path,
    parsed: dict[str, object],
    scripts: dict[str, object],
    manager: str = "npm",
) -> str | None:
    knip_script = scripts.get("knip")
    if isinstance(knip_script, str) and knip_script.strip():
        return run_script_command(manager, "knip")
    if _knip_in_verify_scripts(scripts):
        return None
    return "npx knip" if _declares_knip(root_dir, parsed) else None


# [L3] Shell Line That Runs One Script With `run` For Every Manager: Bare `yarn check`, `bun test`
# Are The Manager's Own Commands, Not The Script; Manager Is Allow-Listed And Script Is A Fixed Key
def run_script_command(manager: str, script: str) -> str:
    safe_manager = manager if manager in PACKAGE_MANAGERS else "npm"
    return f"{safe_manager} run {script}"


# [L3]
def _knip_in_verify_scripts(scripts: dict[str, object]) -> bool:
    for key in NODE_VERIFY_SCRIPT_KEYS:
        command = scripts.get(key)
        if isinstance(command, str) and KNIP_COMMAND_PATTERN.search(command):
            return True
    return False


# [L3]
def _declares_knip(root_dir: Path, parsed: dict[str, object]) -> bool:
    dep_tables = (parsed.get("dependencies"), parsed.get("devDependencies"))
    listed = any(isinstance(table, dict) and "knip" in table for table in dep_tables)
    configured = "knip" in parsed or any((root_dir / name).is_file() for name in KNIP_CONFIG_FILES)
    return listed or configured


# [L3]
def discover_rust_commands(root_dir: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if not (root_dir / "Cargo.toml").is_file():
        return (), ()
    return ("cargo test", "cargo clippy --all-targets"), ("cargo clippy --all-targets",)


# [L3]
def discover_swift_commands(root_dir: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    commands: list[str] = []
    dead_code: list[str] = []
    if (root_dir / "Package.swift").is_file():
        commands.append("swift test")
    if (root_dir / ".swiftlint.yml").is_file():
        commands.append("swiftlint --strict")
    if (root_dir / ".periphery.yml").is_file():
        commands.append("periphery scan")
        dead_code.append("periphery scan")
    return tuple(commands), tuple(dead_code)


# [L3]
def discover_go_commands(root_dir: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    commands: list[str] = []
    dead_code: list[str] = []
    if (root_dir / "go.mod").is_file():
        commands.extend(("go test ./...", "go vet ./..."))
    if (root_dir / ".golangci.yml").is_file() or (root_dir / ".golangci.yaml").is_file():
        commands.append("golangci-lint run")
        dead_code.append("golangci-lint run")
    return tuple(commands), tuple(dead_code)


# [L3] Parsed JSON Object From A Project Config File; None When Missing, Too Large, Or Outside
def _read_json_object(root_dir: Path, name: str) -> dict[str, object] | None:
    path = root_dir / name
    if not path.is_file() or path.stat().st_size > MAX_CONFIG_BYTES:
        return None
    if not path.resolve().is_relative_to(root_dir.resolve()):
        return None
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None
