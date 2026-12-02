"""Pure harness path mapping, JSON pre-validation, and hook config mergers."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from topdown.shell.assets import copy_skill_bundle, skill_names_for_agent
from topdown.shell.harness_hooks import JsonMap, merge_hooks, validate_parsed_json_shape
from topdown.shell.install_text import INSTALL_COMMAND
from topdown.shell.opencode_plugin import PLUGIN_RELPATH

SUPPORTED_AGENTS: tuple[str, ...] = ("antigravity", "claude", "cursor", "generic", "opencode")

AUDIT_RULE_RELPATH = "rules/topdown-audit.md"


@dataclass(frozen=True)
class HarnessTargets:
    """Resolved hook, skill, and rule file paths for one `(agent, scope)` pair."""

    agent: str
    scope: str
    hooks_path: Path | None
    skills_dir: Path
    cursor_rule_path: Path | None = None
    plugin_path: Path | None = None
    audit_rule_path: Path | None = None


# [L0]
def sync_hook_json_file(
    agent: str, hooks_path: Path, *, uninstall: bool, dry_run: bool, digest: bool = True
) -> str:
    """Install or uninstall Topdown's hook block inside a pre-validated JSON file."""
    existed = hooks_path.exists()
    if uninstall and not existed:
        return "missing"
    existing_obj: JsonMap = json.loads(hooks_path.read_text(encoding="utf-8")) if existed else {}
    merged = merge_hooks(agent, existing_obj, uninstall=uninstall, digest=digest)
    if merged is None:
        return _remove_hook_file(hooks_path, dry_run=dry_run)
    if existed and merged == existing_obj:
        return "unchanged"
    if dry_run:
        return "would_update" if existed else "would_create"
    hooks_path.parent.mkdir(parents=True, exist_ok=True)
    hooks_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return "updated" if existed else "created"


# [L3]
def _remove_hook_file(hooks_path: Path, *, dry_run: bool) -> str:
    """Delete (or preview deleting) a hook file whose merged content became empty."""
    if not dry_run:
        hooks_path.unlink()
    return "would_remove" if dry_run else "removed"


# [L0]
def validate_json_targets(paths_with_agent: list[tuple[str, Path]]) -> str | None:
    """Pre-validate all existing JSON targets before mutating any harness files."""
    for agent, target_path in paths_with_agent:
        if not target_path.exists():
            continue
        try:
            raw_text = target_path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return f"Malformed JSON in {target_path}: {exc}"
        shape_error = validate_parsed_json_shape(agent, target_path, parsed)
        if shape_error is not None:
            return shape_error
    return None


# [L3]
def resolve_harness_targets(
    agent: str,
    scope: str,
    *,
    repo_root: Path,
    home_dir: Path,
) -> HarnessTargets:
    """Resolve hook config, skills directory, and rule shim paths for an agent/scope."""
    base_dir = repo_root if scope == "local" else home_dir
    if agent == "antigravity":
        if scope == "local":
            return HarnessTargets(
                agent=agent,
                scope=scope,
                hooks_path=base_dir / ".agents" / "hooks.json",
                skills_dir=base_dir / ".agents" / "skills",
                audit_rule_path=base_dir / ".agents" / AUDIT_RULE_RELPATH,
            )
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=home_dir / ".gemini" / "config" / "hooks.json",
            skills_dir=home_dir / ".gemini" / "config" / "skills",
            audit_rule_path=home_dir / ".gemini" / "config" / AUDIT_RULE_RELPATH,
        )
    if agent == "claude":
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=base_dir / ".claude" / "settings.json",
            skills_dir=base_dir / ".claude" / "skills",
        )
    if agent == "cursor":
        rule_path = (base_dir / ".cursor" / "rules" / "topdown.mdc") if scope == "local" else None
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=base_dir / ".cursor" / "hooks.json",
            skills_dir=base_dir / ".cursor" / "skills",
            cursor_rule_path=rule_path,
        )
    if agent == "generic":
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=None,
            skills_dir=base_dir / ".agents" / "skills",
        )
    if agent == "opencode":
        folder = base_dir / (".opencode" if scope == "local" else ".config/opencode")
        return HarnessTargets(
            agent=agent,
            scope=scope,
            hooks_path=None,
            skills_dir=folder / "skills",
            plugin_path=folder / PLUGIN_RELPATH,
        )
    raise ValueError(f"Unsupported agent: {agent}")


# [L3]
def parse_agent_tokens(raw_value: str) -> tuple[str, ...] | None:
    """Parse comma-separated agent names, expanding `all` to `SUPPORTED_AGENTS`."""
    parts = [part.strip().lower() for part in raw_value.split(",")]
    if not parts or any(not part for part in parts):
        return None
    expanded: list[str] = []
    for part in parts:
        if part == "all":
            expanded.extend(SUPPORTED_AGENTS)
        elif part in SUPPORTED_AGENTS:
            expanded.append(part)
        else:
            return None
    return tuple(dict.fromkeys(expanded))


# [L3]
def sync_skill_directory(
    target: HarnessTargets, *, uninstall: bool, dry_run: bool
) -> list[JsonMap]:
    """Install or remove Topdown's bundled skill folders inside `target.skills_dir`."""
    skill_actions: list[JsonMap] = []
    for skill_name in skill_names_for_agent(target.agent):
        skill_dir = target.skills_dir / skill_name
        if not uninstall:
            status = copy_skill_bundle(skill_name, target.skills_dir, dry_run=dry_run)
        elif not skill_dir.exists():
            status = "missing"
        elif dry_run:
            status = "would_remove"
        else:
            shutil.rmtree(skill_dir)
            status = "removed"
        skill_actions.append(
            {
                "agent": target.agent,
                "scope": target.scope,
                "kind": "skill",
                "path": str(skill_dir),
                "status": status,
            }
        )
    return skill_actions


# [L3]
def sync_text_file(target: Path, content: str, *, uninstall: bool, dry_run: bool) -> str:
    """Create, update, or remove one file whose whole text Topdown owns."""
    existed = target.exists()
    if uninstall:
        if not existed:
            return "missing"
        if not dry_run:
            target.unlink()
        return "would_remove" if dry_run else "removed"
    if existed and target.read_text(encoding="utf-8") == content:
        return "unchanged"
    if dry_run:
        return "would_update" if existed else "would_create"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return "updated" if existed else "created"


# [L3]
def topdown_path_warning() -> str | None:
    """Warn when the `topdown` binary used by hook commands is not on PATH."""
    if shutil.which("topdown") is not None:
        return None
    return (
        "WARNING: `topdown` is not on PATH, so the installed `topdown hook` command will fail "
        f"silently in your harness. Install the CLI globally (e.g. `{INSTALL_COMMAND}`) "
        "and run `topdown doctor`."
    )
