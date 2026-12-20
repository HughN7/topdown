"""`topdown doctor`: Python version, grammar provenance, PATH visibility, and config health."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import load_config_from_toml
from topdown.core.ir.parser_loader import (
    DOCTOR_HINT,
    GRAMMAR_NAMES,
    PACK_DIST,
    WHEEL_ENTRYPOINTS,
    GrammarFacts,
    GrammarInfo,
    grammar_info,
    prefetch_pack_grammar,
)
from topdown.core.report.schema import SCHEMA_VERSION
from topdown.shell.doctor_setup import harness_setup_rows, hook_command_rows, opencode_rows
from topdown.shell.git import git_root_of
from topdown.shell.grammar_probe import module_available, probe_grammar_facts
from topdown.shell.harness_hooks import TOPDOWN_PRE_TOOL_COMMAND
from topdown.shell.install_text import REINSTALL_COMMAND, extra_install_command
from topdown.shell.onboard_report import check_lines
from topdown.shell.runner import find_config_path
from topdown.shell.setup_health import setup_health
from topdown.shell.stop_crash import last_crash
from topdown.shell.tier_tag_notice import tier_tag_removed_notice

MIN_PYTHON = (3, 12)
CORE_MODULE = "tree_sitter"
FAIL_EXIT = 2
PACK_MISSING = "{dist} not installed; run: {command}"
PACK_FAILED = "pack download failed: {cause}"
PACK_WHEEL_USED = "{head}; the installed wheel is used"
PACK_REINSTALL = "{head}; run: {command}"
PACK_NETWORK = "{head}; check network or run `topdown doctor --prefetch` online"
PACK_UNVERIFIED = "pack {version} available, not verified; run: topdown doctor --prefetch"
GRAMMAR_OK = "{source} {version} (ABI {abi})"
GRAMMAR_OPTIONAL = "optional grammar; run: {command}"
SETTINGS_NAMES = ("settings.json", "settings.local.json")
REQUIRED_TOOLS = ("Bash", "PowerShell", "Edit")


class Check(NamedTuple):
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str
    grammar: GrammarInfo | None = None


# [entry] Entry Point: Print Health Checks; Exit 2 If Any Check Fails (PATH Misses Only Warn)
def run_doctor(*, config_path: Path | None = None, as_json: bool = False) -> int:
    checks = [
        check_python(),
        check_tree_sitter(),
        *check_grammars(),
        check_path(),
        check_pre_tool_hook(),
        *check_harness_setup(),
        *check_hook_command(),
        check_config(config_path or find_config_path(Path.cwd())),
        *check_setup(Path.cwd()),
        *check_stop_crash(Path.cwd()),
    ]
    code = _emit(checks, as_json)
    notice = "" if as_json else tier_tag_removed_notice(Path.cwd(), config_path)
    if notice:  # Why: a human-only line; the JSON envelope stays as it was
        print(notice)
    extra = [] if as_json else check_lines(config_path or find_config_path(Path.cwd()))
    if extra:  # Why: warnings only, text only; the JSON rows and the exit code stay as they were
        print("\n".join(extra))
    return code


# [entry] `topdown doctor --prefetch`: Download And Load Every Grammar Via The Pack; Exit 2 On
# Failure
def run_prefetch(*, as_json: bool = False) -> int:
    facts = probe_grammar_facts()
    checks = [
        grammar_check(prefetch_pack_grammar(lang, facts[lang]), facts[lang])
        for lang in GRAMMAR_NAMES
    ]
    return _emit(checks, as_json)


# Print Checks As Text Or A JSON Envelope; Return The Exit Code
def _emit(checks: list[Check], as_json: bool) -> int:
    if as_json:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "checks": [check_row(check) for check in checks],
        }
        print(json.dumps(payload, indent=2))
    else:
        print("\n".join(format_check(check) for check in checks))
    return FAIL_EXIT if any(check.status == "fail" for check in checks) else 0


# JSON Row For One Check; Grammar Rows Also Carry source, version and abi
def check_row(check: Check) -> dict[str, object]:
    row: dict[str, object] = {"name": check.name, "status": check.status, "detail": check.detail}
    if check.grammar is not None:
        row.update(
            source=check.grammar.source, version=check.grammar.version, abi=check.grammar.abi
        )
    return row


# Human-Readable Single Check Line
def format_check(check: Check) -> str:
    return f"[{check.status.upper():4}] {check.name}: {check.detail}"


# Python Interpreter Version Gate
def check_python() -> Check:
    found = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        return Check("python", "ok", found)
    need = ".".join(str(part) for part in MIN_PYTHON)
    return Check("python", "fail", f"{found} (Topdown needs >= {need})")


# tree-sitter Core Binding (Required By Every Grammar Wheel)
def check_tree_sitter() -> Check:
    if module_available(CORE_MODULE):
        return Check("tree-sitter", "ok", f"core module {CORE_MODULE} installed")
    return Check("tree-sitter", "fail", f"missing {CORE_MODULE}; run: {REINSTALL_COMMAND}")


# Grammars served only by the optional language pack (no compatible wheel on PyPI)
OPTIONAL_PACK_GRAMMARS = frozenset({"zig"})


# One Row Per Grammar: Provenance (wheel or pack), Version And ABI; Fail When Unusable
def check_grammars() -> list[Check]:
    facts = probe_grammar_facts()
    return [grammar_check(grammar_info(lang, facts[lang]), facts[lang]) for lang in GRAMMAR_NAMES]


# Doctor Row For One Grammar: Fail When Unusable, Warn When A Wheel Still Serves It
def grammar_check(provenance: GrammarInfo, facts: GrammarFacts) -> Check:
    name = f"grammar {provenance.language}"
    if provenance.source == "missing":
        status, detail = _missing_row(provenance, facts)
        return Check(name, status, detail, provenance)
    if provenance.error is not None:
        return Check(name, "fail", provenance.error, provenance)
    if provenance.abi is None:
        detail = PACK_UNVERIFIED.format(version=provenance.version)
        return Check(name, "warn", detail, provenance)
    detail = GRAMMAR_OK.format(
        source=provenance.source, version=provenance.version, abi=provenance.abi
    )
    return Check(name, "ok", detail, provenance)


# Status And Detail For A Grammar With No Usable Source; Each Cause Gets Its Own Hint
def _missing_row(provenance: GrammarInfo, facts: GrammarFacts) -> tuple[str, str]:
    base = (provenance.error or "").removesuffix(f"; {DOCTOR_HINT}.")
    lang = provenance.language
    # The cause sits in the parentheses: "pack: ...", "wheel: ..." or "<dist> is not installed"
    cause = base.partition(" (")[2].removesuffix(")")
    if cause.startswith("wheel: "):  # the installed wheel itself failed to load: nothing to install
        return "fail", base
    if lang in OPTIONAL_PACK_GRAMMARS and not facts.pack_installed:
        return "warn", GRAMMAR_OPTIONAL.format(command=extra_install_command(lang))
    if not cause.startswith("pack: "):
        return "fail", f"{base}; run: {REINSTALL_COMMAND}"
    # A failed pack download is only a warning when the installed wheel still serves this grammar
    serves = lang in WHEEL_ENTRYPOINTS and facts.wheel_installed
    if not facts.pack_installed:  # no pack module means no download was attempted to fail
        status = "warn" if serves else "fail"
        return status, PACK_MISSING.format(dist=PACK_DIST, command=REINSTALL_COMMAND)
    head = PACK_FAILED.format(cause=cause.removeprefix("pack: "))
    if serves:
        return "warn", PACK_WHEEL_USED.format(head=head)
    if lang in WHEEL_ENTRYPOINTS:
        return "fail", PACK_REINSTALL.format(head=head, command=REINSTALL_COMMAND)
    return "fail", PACK_NETWORK.format(head=head)


# The PreToolUse Guard That Makes Claude Code Ask A Human Before Push Or Setup Changes
def check_pre_tool_hook(home: Path | None = None, cwd: Path | None = None) -> Check:
    places = _claude_dirs(cwd or Path.cwd(), home or Path.home())
    if not any(place.is_dir() for place in places):
        return Check("pre-tool hook", "ok", "Claude Code is not in use here; nothing to check")
    covered: set[str] = set()
    for place in places:
        for name in SETTINGS_NAMES:
            covered |= _guarded_tools(place / name)
    missing = [tool for tool in REQUIRED_TOOLS if tool not in covered]
    if not missing:
        return Check("pre-tool hook", "ok", "Claude Code asks a human before pushes and hook edits")
    return Check(
        "pre-tool hook",
        "warn",
        f"not covering {', '.join(missing)}; run `topdown setup` so a human approves "
        "pushes and settings changes",
    )


# Hook entries, installed skills and the digest, per Claude Code settings folder
def check_harness_setup(home: Path | None = None, cwd: Path | None = None) -> list[Check]:
    places = _claude_dirs(cwd or Path.cwd(), home or Path.home())
    opencode = [place.parent / ".opencode" for place in places[:-1]]
    opencode.append(places[-1].parent / ".config" / "opencode")
    return [Check(*row) for row in [*harness_setup_rows(places), *opencode_rows(opencode)]]


# Installed Hook Command Executable, Version, And Import Self-Check
def check_hook_command(home: Path | None = None, cwd: Path | None = None) -> list[Check]:
    places = _claude_dirs(cwd or Path.cwd(), home or Path.home())
    return [Check(*row) for row in hook_command_rows(places)]


# The `.claude` Folders That Can Hold Settings: Project Folders Up To The Git Root, Then Home
def _claude_dirs(start: Path, home: Path) -> list[Path]:
    folders = [start]
    for parent in [start, *start.parents]:
        if (parent / ".git").exists():
            folders = [start, *[up for up in start.parents if parent in (up, *up.parents)]]
            break
    return [*(folder / ".claude" for folder in folders), home / ".claude"]


# The Tools The Topdown PreToolUse Entries In One Settings File Match (Unreadable: None)
def _guarded_tools(settings_path: Path) -> set[str]:
    try:
        hooks = json.loads(settings_path.read_text(encoding="utf-8")).get("hooks")
    except (OSError, ValueError, AttributeError):
        return set()
    entries = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
    tools: set[str] = set()
    for entry in entries if isinstance(entries, list) else []:
        nested = entry.get("hooks") if isinstance(entry, dict) else None
        commands = [hook.get("command") for hook in nested or [] if isinstance(hook, dict)]
        if TOPDOWN_PRE_TOOL_COMMAND in commands:
            matcher = entry.get("matcher") or "*"
            tools |= set(REQUIRED_TOOLS) if matcher == "*" else set(str(matcher).split("|"))
    return tools


# `topdown` Binary Visibility (Hooks Invoke It By Name)
def check_path() -> Check:
    found = shutil.which("topdown")
    if found is not None:
        return Check("path", "ok", f"topdown -> {found}")
    return Check("path", "warn", "`topdown` is not on PATH; `topdown hook` will fail in harnesses")


# The Setup Health Check (The Same Verdict Stop Blocks On): Fail With Its Problem Lines
def check_setup(start: Path) -> list[Check]:
    git_root = git_root_of(start)
    if git_root is None:
        return []
    health = setup_health(git_root)
    if health.ok:
        return [Check("setup", "ok", "a usable base exists and the config is in place")]
    detail = "".join(f"\n  - {line}" for line in health.problems)
    return [
        Check(
            "setup",
            "fail",
            f"unhealthy; a human must restore topdown.toml or run topdown init --force{detail}",
        )
    ]


# topdown.toml Presence And Syntax/Schema Validity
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


# The Most Recent Internal Stop Crash On Record, As A Warning (No Row When There Is None)
def check_stop_crash(start: Path) -> list[Check]:
    try:
        crash = last_crash(start)
    except (OSError, ValueError):  # Why: an unreadable log must not fail the health report.
        return []
    if crash is None:
        return []
    detail = f"{crash.get('error', 'unknown error')} at {crash.get('ts', 'an unknown time')}"
    return [Check("last Stop crash", "warn", f"{detail}; the Stop hook failed closed on it")]
