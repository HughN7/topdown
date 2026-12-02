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
    parsed = _read_package_object(root_dir)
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
    declared = _declared_manager(_read_package_object(root_dir))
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


# [L3] Parsed package.json As A Dict, Or None When Missing, Unreadable, Or Not An Object
def _read_package_object(root_dir: Path) -> dict[str, object] | None:
    package_path = root_dir / "package.json"
    if not package_path.is_file():
        return None
    try:
        parsed = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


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


# [L3] The tasks Map Of The First deno config found; JSONC with comments reads as no tasks
def _deno_tasks(root_dir: Path) -> dict[str, object]:
    for config_name in ("deno.json", "deno.jsonc"):
        config_path = root_dir / config_name
        if not config_path.is_file():
            continue
        try:
            parsed = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return {}
        raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else None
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


# [L3] Shell Line That Runs One Script; Manager Is Allow-Listed And Script Is A Fixed Key
def run_script_command(manager: str, script: str) -> str:
    safe_manager = manager if manager in PACKAGE_MANAGERS else "npm"
    if safe_manager == "yarn":
        return f"yarn {script}"
    if safe_manager == "bun":
        return f"bun run {script}"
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
