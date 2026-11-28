"""Repository scanning for `topdown init`: languages, frameworks, zones, and boundary candidates."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from topdown.shell.discovery import SKIP_DIRS
from topdown.shell.verify_discovery import discover_verify_commands

EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "typescript",
    ".jsx": "typescript",
    ".mjs": "typescript",
    ".cjs": "typescript",
    ".rs": "rust",
    ".swift": "swift",
    ".go": "go",
    ".c": "c",
    ".h": "c",
    ".zig": "zig",
}
LANG_PACK_PATHS: dict[str, str] = {
    "python": "languages/python.md",
    "typescript": "languages/typescript.md",
    "rust": "languages/rust.md",
    "swift": "languages/swift.md",
}
AGENT_MARKER_PATHS = ("AGENTS.md", "CLAUDE.md", ".cursor", ".claude", ".github/workflows")
OPTIONAL_EXCLUDE_CANDIDATES = ("generated", "migrations", "dist", "build")
SVELTE_STATE_SUFFIXES = (".svelte.ts", ".svelte.js")
FRONTEND_UI_SUFFIXES = frozenset({".tsx", ".jsx"})
SVELTE_STATE_ZONE = "zones/svelte-state.md"
FRONTEND_UI_ZONE = "zones/frontend-ui.md"
CONTAINER_DIRS = frozenset(
    {"src", "lib", "app", "packages", "internal", "pkg", "crates", "Sources"}
)
PURE_HINTS = frozenset({"core", "domain", "models", "model", "entities", "logic", "types"})
SHELL_HINTS = frozenset(
    {"adapters", "adapter", "api", "cli", "shell", "infra", "infrastructure", "io", "server"}
    | {"routes", "handlers", "scripts", "prototypes", "cmd"}
)


@dataclass(frozen=True)
class RepoScan:
    root_dir: Path
    languages: tuple[str, ...]
    frameworks: tuple[str, ...]
    recommended_zones: tuple[str, ...]
    existing_agent_files: tuple[str, ...]
    suggested_excludes: tuple[str, ...]
    suggested_verify_commands: tuple[str, ...] = ()
    source_dirs: tuple[str, ...] = ()
    candidate_pure_dirs: tuple[str, ...] = ()
    candidate_shell_dirs: tuple[str, ...] = ()


# [L1] Walk The Repo Once For Languages, Frameworks, Zones, Source Dirs, And Boundary Hints
def scan_repo_layout(root_dir: Path) -> RepoScan:
    langs: set[str] = set()
    frameworks: set[str] = set()
    source_dirs: set[str] = set()
    has_frontend_ui = False
    for path in root_dir.rglob("*"):
        if not path.is_file() or path.name.lower().endswith(".d.ts"):
            continue
        rel_parts = path.relative_to(root_dir).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        lang, framework, is_ui = classify_source_path(path)
        if lang is not None:
            langs.add(lang)
            source_dirs.add(source_dir_of(rel_parts))
        if framework is not None:
            frameworks.add(framework)
        has_frontend_ui = has_frontend_ui or is_ui
    zones: list[str] = []
    if "svelte" in frameworks:
        zones.extend((SVELTE_STATE_ZONE, FRONTEND_UI_ZONE))
    elif has_frontend_ui:
        zones.append(FRONTEND_UI_ZONE)
    dirs = tuple(sorted(name for name in source_dirs if name))
    return RepoScan(
        root_dir=root_dir,
        languages=tuple(sorted(langs)),
        frameworks=tuple(sorted(frameworks)),
        recommended_zones=tuple(zones),
        existing_agent_files=tuple(
            marker for marker in AGENT_MARKER_PATHS if (root_dir / marker).exists()
        ),
        suggested_excludes=tuple(
            candidate
            for candidate in OPTIONAL_EXCLUDE_CANDIDATES
            if (root_dir / candidate).is_dir()
        ),
        suggested_verify_commands=discover_verify_commands(root_dir),
        source_dirs=dirs,
        candidate_pure_dirs=tuple(name for name in dirs if hint_of(name) == "pure"),
        candidate_shell_dirs=tuple(name for name in dirs if hint_of(name) == "shell"),
    )


# [L3] Language, Framework, And Frontend-UI Flag For One Source Path
def classify_source_path(path: Path) -> tuple[str | None, str | None, bool]:
    lower_name = path.name.lower()
    suffix = path.suffix.lower()
    if lower_name.endswith(SVELTE_STATE_SUFFIXES) or suffix == ".svelte":
        return "typescript", "svelte", True
    return EXT_TO_LANG.get(suffix), None, suffix in FRONTEND_UI_SUFFIXES


# [L3] Candidate Boundary Directory For A Source File (Empty For Root-Level Files)
def source_dir_of(rel_parts: tuple[str, ...]) -> str:
    dir_parts = rel_parts[:-1]
    if not dir_parts:
        return ""
    keep = 2 if dir_parts[0] in CONTAINER_DIRS and len(dir_parts) > 1 else 1
    return "/".join(dir_parts[:keep])


# [L3] "pure" | "shell" | "" By Directory Basename (Hints Only; Never Applied Silently)
def hint_of(rel_dir: str) -> str:
    name = rel_dir.rsplit("/", 1)[-1].lower()
    if name in PURE_HINTS:
        return "pure"
    return "shell" if name in SHELL_HINTS else ""


# [L3] Comma-Split, Slash-Normalized, Glob-Stripped, De-Duplicated Directory List
def normalize_dirs(raw_dirs: Sequence[str]) -> tuple[str, ...]:
    parts = [part for raw in raw_dirs for part in raw.split(",")]
    slashed = [part.strip().replace("\\", "/").removesuffix("/**") for part in parts]
    cleaned = [entry.strip("/").removeprefix("./") for entry in slashed]
    return tuple(dict.fromkeys(entry for entry in cleaned if entry))
