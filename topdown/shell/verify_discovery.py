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


# [L0]
def discover_verify_commands(root_dir: Path) -> tuple[str, ...]:
    python_cmds, _ = discover_python_commands(root_dir)
    node_cmds, _ = discover_node_commands(root_dir)
    rust_cmds, _ = discover_rust_commands(root_dir)
    swift_cmds, _ = discover_swift_commands(root_dir)
    go_cmds, _ = discover_go_commands(root_dir)
    return tuple(dict.fromkeys((*python_cmds, *node_cmds, *rust_cmds, *swift_cmds, *go_cmds)))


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
    package_path = root_dir / "package.json"
    if not package_path.is_file():
        return (), ()
    try:
        parsed = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return (), ()
    if not isinstance(parsed, dict):
        return (), ()
    raw_scripts = parsed.get("scripts")
    scripts = raw_scripts if isinstance(raw_scripts, dict) else {}
    commands = [*node_script_commands(scripts), *node_lint_fallback(root_dir, scripts)]
    knip_cmd = discover_node_knip_command(root_dir, parsed, scripts)
    if knip_cmd is None:
        return tuple(commands), ()
    return (*commands, knip_cmd), (knip_cmd,)


# [L2]
def node_script_commands(scripts: dict[str, object]) -> list[str]:
    commands: list[str] = []
    for key in NODE_VERIFY_SCRIPT_KEYS:
        script_cmd = scripts.get(key)
        if not isinstance(script_cmd, str) or not script_cmd.strip():
            continue
        commands.append(f"npm run {key}")
        if key == "test" and needs_vitest_run(script_cmd):
            commands.append("vitest run")
    return commands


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
) -> str | None:
    if _is_nonempty_str(scripts.get("knip")):
        return "npm run knip"
    if _knip_in_verify_scripts(scripts):
        return None
    return "npx knip" if _declares_knip(root_dir, parsed) else None


# [L3]
def _is_nonempty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


# [L3]
def _knip_in_verify_scripts(scripts: dict[str, object]) -> bool:
    commands = (scripts.get(key) for key in NODE_VERIFY_SCRIPT_KEYS)
    return any(isinstance(cmd, str) and KNIP_COMMAND_PATTERN.search(cmd) for cmd in commands)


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
