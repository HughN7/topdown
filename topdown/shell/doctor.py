"""`topdown doctor`: Python version, grammar wheels, PATH visibility, and topdown.toml health."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import load_config_from_toml
from topdown.core.ir.parser_loader import WHEEL_ENTRYPOINTS
from topdown.shell.runner import find_config_path

MIN_PYTHON = (3, 12)
PACK_MODULE = "tree_sitter_language_pack"
CORE_MODULE = "tree_sitter"
FAIL_EXIT = 2


class Check(NamedTuple):
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str


# [L0] Entry Point: Print Health Checks; Exit 2 If Any Check Fails (PATH Misses Only Warn)
def run_doctor(*, config_path: Path | None = None, as_json: bool = False) -> int:
    checks = [
        check_python(),
        check_tree_sitter(),
        *check_grammars(),
        check_path(),
        check_config(config_path or find_config_path(Path.cwd())),
    ]
    if as_json:
        print(json.dumps({"checks": [check._asdict() for check in checks]}, indent=2))
    else:
        print("\n".join(format_check(check) for check in checks))
    return FAIL_EXIT if any(check.status == "fail" for check in checks) else 0


# [L3] Human-Readable Single Check Line
def format_check(check: Check) -> str:
    return f"[{check.status.upper():4}] {check.name}: {check.detail}"


# [L3] Python Interpreter Version Gate
def check_python() -> Check:
    found = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        return Check("python", "ok", found)
    need = ".".join(str(part) for part in MIN_PYTHON)
    return Check("python", "fail", f"{found} (Topdown needs >= {need})")


# [L2] tree-sitter Core Binding (Required By Every Grammar Wheel)
def check_tree_sitter() -> Check:
    if module_available(CORE_MODULE):
        return Check("tree-sitter", "ok", f"core module {CORE_MODULE} installed")
    return Check("tree-sitter", "fail", f"missing {CORE_MODULE}; run: pip install tree-sitter")


# [L2] One Check Per Language: Wheel Installed, Else Language-Pack Fallback, Else Fail
def check_grammars() -> list[Check]:
    pack_ready = module_available(PACK_MODULE)
    checks: list[Check] = []
    for lang, (module_name, _) in WHEEL_ENTRYPOINTS.items():
        if module_available(module_name):
            checks.append(Check(f"grammar:{lang}", "ok", f"wheel {module_name}"))
        elif pack_ready:
            checks.append(Check(f"grammar:{lang}", "ok", f"{PACK_MODULE} fallback"))
        else:
            hint = f"missing wheel {module_name}; run: pip install {module_name.replace('_', '-')}"
            checks.append(Check(f"grammar:{lang}", "fail", hint))
    return checks


# [L3] `topdown` Binary Visibility (Hooks Invoke It By Name)
def check_path() -> Check:
    found = shutil.which("topdown")
    if found is not None:
        return Check("path", "ok", f"topdown -> {found}")
    return Check("path", "warn", "`topdown` is not on PATH; `topdown hook` will fail in harnesses")


# [L3] topdown.toml Presence And Syntax/Schema Validity
def check_config(config_path: Path | None) -> Check:
    if config_path is None:
        return Check("config", "ok", "no topdown.toml found (defaults: all rules ON)")
    try:
        text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Check("config", "fail", f"cannot read {config_path}: {exc}")
    _, error = load_config_from_toml(text, config_path.parent.as_posix())
    if error is not None:
        return Check("config", "fail", f"{config_path}: {error}")
    return Check("config", "ok", f"{config_path} is valid")


# [L3] True When A Top-Level Module Can Be Imported (Without Importing It)
def module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False
