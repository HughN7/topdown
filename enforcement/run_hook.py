"""PostToolUse hook dispatcher for Topdown (Claude Code, Cursor, Antigravity).

Reads hook JSON from stdin, locates the edited file_path, runs the matching single-file
Topdown checker, and exits 2 with actionable refactor guidance on stderr if violations exist.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ENFORCEMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = ENFORCEMENT_DIR.parent
TS_EXTENSIONS = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})
ENGINE_EXTENSIONS = frozenset({".swift", ".go", ".svelte"})
OUTLINE_SCRIPTS = frozenset({"check_python.py", "check_ts.mjs"})
MAX_VIOLATION_LINES = 15
MAX_OUTLINE_LINES = 25
LOCKED_CONFIG_FILENAMES = frozenset({"topdown.toml", "AGENTS.md"})
LOCKED_RULE_DIRS = frozenset({"core", "languages", "zones"})
LOCK_ENABLED_VALUES = frozenset({"1", "true", "yes"})


# [L0] Hook CLI Entrypoint
def main() -> int:
    raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    target_path = extract_file_path(raw_input)
    if target_path is None:
        return finish_clean_hook(raw_input)
    is_lock_enabled = os.environ.get("TOPDOWN_LOCK_CONFIGS", "").strip().lower() in LOCK_ENABLED_VALUES
    if is_lock_enabled and is_locked_config_path(target_path):
        print(
            f"Topdown config lock (TOPDOWN_LOCK_CONFIGS=1): Refusing edit to '{target_path}'. "
            "Refactor source code instead of weakening rules/config; ask a human to approve rule changes.",
            file=sys.stderr,
        )
        return 2
    if not target_path.is_file() or target_path.name.endswith(".d.ts"):
        return finish_clean_hook(raw_input)
    command = build_checker_command(target_path)
    if not command:
        return finish_clean_hook(raw_input)
    env = build_subprocess_env()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if proc.returncode == 0:
        return finish_clean_hook(raw_input)
    output_parts = [part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()]
    output = "\n".join(output_parts)
    if proc.returncode != 1:
        print(f"Topdown checker skipped ({target_path}): {output}", file=sys.stderr)
        return finish_clean_hook(raw_input)
    needs_outline = ("CANON-01" in output or "LLM-08" in output) and supports_outline(command)
    capped_output = cap_violation_output(output)
    guidance = f"Topdown violations in {target_path}:\n{capped_output}"
    if needs_outline:
        outline = fetch_module_outline(command, env)
        if outline:
            guidance = f"{guidance}\nModule outline:\n{outline}"
    print(guidance, file=sys.stderr)
    return 2


# [L0] Emit Clean Hook Response
def finish_clean_hook(raw_input: str) -> int:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict) and "hookEventName" in payload:
        print("{}")
    return 0


# [L3] Extract Target File Path
def extract_file_path(raw_input: str) -> Path | None:
    if not raw_input.strip():
        return None
    try:
        payload = json.loads(raw_input)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    tool_input = payload.get("tool_input")
    tool_call = payload.get("toolCall")
    tool_args = tool_call.get("args") if isinstance(tool_call, dict) else None
    candidates = [
        tool_args.get("Path") if isinstance(tool_args, dict) else None,
        tool_args.get("TargetFile") if isinstance(tool_args, dict) else None,
        tool_args.get("AbsolutePath") if isinstance(tool_args, dict) else None,
        tool_args.get("file_path") if isinstance(tool_args, dict) else None,
        tool_args.get("path") if isinstance(tool_args, dict) else None,
        tool_input.get("file_path") if isinstance(tool_input, dict) else None,
        tool_input.get("path") if isinstance(tool_input, dict) else None,
        payload.get("file_path"),
        payload.get("path"),
    ]
    for raw_path in candidates:
        if isinstance(raw_path, str) and raw_path.strip():
            return Path(raw_path)
    return None


# [L3] Build Language Checker Command
def build_checker_command(target_path: Path) -> tuple[str, ...]:
    suffix = target_path.suffix.lower()
    if suffix == ".py":
        return (sys.executable, str(ENFORCEMENT_DIR / "check_python.py"), str(target_path))
    if suffix == ".rs":
        return (sys.executable, str(ENFORCEMENT_DIR / "check_rust.py"), str(target_path))
    if suffix in TS_EXTENSIONS:
        js_bin = shutil.which("node") or shutil.which("bun")
        if js_bin is None:
            return ()
        return (js_bin, str(ENFORCEMENT_DIR / "check_ts.mjs"), str(target_path))
    engine_spec = importlib.util.find_spec("engine")
    has_engine = (REPO_ROOT / "engine" / "cli.py").is_file() or (
        engine_spec is not None
        and engine_spec.submodule_search_locations is not None
        and importlib.util.find_spec("engine.cli") is not None
    )
    if suffix in ENGINE_EXTENSIONS and has_engine and importlib.util.find_spec("tree_sitter_language_pack") is not None:
        return (sys.executable, "-m", "engine.cli", str(target_path))
    return ()


# [L3] Build Subprocess Environment
def build_subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    repo_str = str(REPO_ROOT)
    env["PYTHONPATH"] = f"{repo_str}{os.pathsep}{existing}" if existing else repo_str
    return env


# [L3] Check Outline Support
def supports_outline(command: tuple[str, ...]) -> bool:
    if len(command) < 2:
        return False
    checker_tokens = command[:-1]
    return any(
        Path(token).name in OUTLINE_SCRIPTS or token == "engine.cli"
        for token in checker_tokens
    )


# [L0] Fetch Module Outline Subprocess
def fetch_module_outline(command: tuple[str, ...], env: dict[str, str]) -> str:
    if len(command) < 2:
        return ""
    outline_cmd = (*command[:-1], "--outline", command[-1])
    try:
        proc = subprocess.run(
            outline_cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=5,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    stdout_text = proc.stdout or ""
    if proc.returncode != 0 or not stdout_text.strip():
        return ""
    lines = stdout_text.rstrip("\r\n").splitlines()
    if len(lines) > MAX_OUTLINE_LINES:
        lines = [*lines[:MAX_OUTLINE_LINES], "... (truncated)"]
    return "\n".join(lines)


# [L3] Cap Hook Violation Output
def cap_violation_output(output: str, max_lines: int = MAX_VIOLATION_LINES) -> str:
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) <= max_lines:
        return output
    omitted_count = len(lines) - max_lines
    return "\n".join(
        [
            *lines[:max_lines],
            f"... (+{omitted_count} more violations omitted; run checker directly for full output)",
        ]
    )


# [L3] Check Locked Config Path
def is_locked_config_path(target_path: Path) -> bool:
    if target_path.name in LOCKED_CONFIG_FILENAMES:
        return True
    if target_path.suffix.lower() != ".md":
        return False
    return any(part in LOCKED_RULE_DIRS for part in target_path.parts)


if __name__ == "__main__":
    raise SystemExit(main())
