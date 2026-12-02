"""Repository scanning for `topdown init`: languages, zones, boundary candidates, and findings."""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from topdown.core.config_order import OrderDirection
from topdown.core.models import ParsedBlock, RuleSpec
from topdown.core.report.level_proposal import UNLINKED_TODO_KEY, propose_levels, propose_order
from topdown.core.rules.canon01_order import OrderTally, order_edge_tally
from topdown.core.testing_scope import is_test_path
from topdown.shell.discovery import SKIP_DIR_SUFFIXES, SKIP_DIRS, is_skipped_dir_name
from topdown.shell.runner import evaluate_session, relative_posix, scan_paths
from topdown.shell.verify_discovery import discover_verify_commands, discover_verify_notes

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


WORKSPACE_ITEM = re.compile(r"""^\s*-\s*["']?([^"'\s#]+)["']?\s*(#.*)?$""")


@dataclass(frozen=True)
class FindingScan:
    """Rule-engine findings over the discovered sources: per-key counts, code size, test share."""

    file_count: int = 0
    test_file_count: int = 0
    test_dirs: tuple[str, ...] = ()
    kloc: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)
    order_callee_below: int = 0
    order_callee_above: int = 0


@dataclass(frozen=True)
class RepoScan:
    root_dir: Path
    languages: tuple[str, ...]
    frameworks: tuple[str, ...]
    recommended_zones: tuple[str, ...]
    existing_agent_files: tuple[str, ...]
    suggested_excludes: tuple[str, ...]
    suggested_verify_commands: tuple[str, ...] = ()
    verify_notes: tuple[str, ...] = ()
    source_dirs: tuple[str, ...] = ()
    candidate_pure_dirs: tuple[str, ...] = ()
    candidate_shell_dirs: tuple[str, ...] = ()
    findings: FindingScan = field(default_factory=FindingScan)


# [L0] Walk The Repo Once For Languages, Frameworks, Zones, Source Dirs, Boundary Hints, Findings
def scan_repo_layout(root_dir: Path) -> RepoScan:
    langs: set[str] = set()
    frameworks: set[str] = set()
    source_dirs: set[str] = set()
    has_frontend_ui = False
    for path in root_dir.rglob("*"):
        if not path.is_file() or path.name.lower().endswith(".d.ts"):
            continue
        rel_parts = path.relative_to(root_dir).parts
        if any(is_skipped_dir_name(part) for part in rel_parts[:-1]):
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
        verify_notes=discover_verify_notes(root_dir),
        source_dirs=dirs,
        candidate_pure_dirs=tuple(name for name in dirs if hint_of(name) == "pure"),
        candidate_shell_dirs=tuple(name for name in dirs if hint_of(name) == "shell"),
        findings=scan_findings(root_dir),
    )


# [L3] Names The Scan Always Skips (Fixed In Code; The Scan Does Not Read .gitignore)
def fixed_skip_names() -> tuple[str, ...]:
    return (*sorted(SKIP_DIRS), *(f"*{suffix}" for suffix in SKIP_DIR_SUFFIXES))


# [L1] Run The Rule Engine Over The Discovered Sources (Same File Set As check)
def scan_findings(root_dir: Path) -> FindingScan:
    session, _error = scan_paths([str(root_dir)])
    if session is None:
        return FindingScan()
    counts = Counter(
        RuleSpec(entry.rule, entry.category).key for entry in evaluate_session(session)
    )
    root_rel = tuple(
        relative_posix(Path(parsed.abs_path_str), root_dir) for parsed in session.parsed
    )
    test_paths = tuple(rel for rel in root_rel if is_test_path(rel, session.config))
    code_lines = 0
    order_below = 0
    order_above = 0
    for parsed in session.parsed:
        for block in parsed.blocks:
            code_lines += block_code_lines(block)
            tally = order_edge_tally(block, session.config)
            order_below += tally.callee_below
            order_above += tally.callee_above
    return FindingScan(
        file_count=len(root_rel),
        test_file_count=len(test_paths),
        test_dirs=test_dirs_of(test_paths),
        kloc=code_lines / 1000,
        counts=dict(counts),
        order_callee_below=order_below,
        order_callee_above=order_above,
    )


# [L2] Levels Proposed For This Repo From Its Scan (Dense Block Rules Warn, Plain TODOs Off)
def proposed_levels(scan: RepoScan) -> dict[str, str]:
    findings = scan.findings
    return propose_levels(
        findings.counts,
        findings.kloc,
        has_plain_todos=findings.counts.get(UNLINKED_TODO_KEY, 0) > 0,
    )


# [L2] Order Direction The Existing Call Edges Suggest (Callees-First Needs A Clear Majority)
def proposed_order(scan: RepoScan) -> OrderDirection:
    findings = scan.findings
    return propose_order(OrderTally(findings.order_callee_below, findings.order_callee_above))


# [L3] Parent Directories Of The Test-Classified Files, Sorted And De-Duplicated
def test_dirs_of(test_paths: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({PurePosixPath(path).parent.as_posix() for path in test_paths}))


# [L3] Non-Blank, Non-Comment Lines Of One Parsed Block
def block_code_lines(block: ParsedBlock) -> int:
    return sum(
        1
        for line_no, text in enumerate(block.raw_lines, start=1)
        if line_no not in block.comment_lines and text.strip()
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
    parts: list[str] = []
    for raw in raw_dirs:
        parts.extend(raw.split(","))
    slashed = [part.strip().replace("\\", "/").removesuffix("/**") for part in parts]
    cleaned = [entry.strip("/").removeprefix("./") for entry in slashed]
    return tuple(dict.fromkeys(entry for entry in cleaned if entry))


# [L1] Package Dirs Declared By package.json, pnpm-workspace.yaml, Or Cargo.toml (Existing Only)
def detect_workspace_packages(root_dir: Path) -> tuple[str, ...]:
    patterns = (
        *_package_json_globs(root_dir),
        *_yaml_list_items(_read_text_or_none(root_dir / "pnpm-workspace.yaml"), "packages"),
        *_cargo_member_globs(root_dir),
    )
    return _expand_workspace_globs(root_dir, patterns)


# [L2] Globs From package.json "workspaces" (A Plain List, Or An Object With "packages")
def _package_json_globs(root_dir: Path) -> list[str]:
    manifest = _parse_json_object(_read_text_or_none(root_dir / "package.json"))
    workspaces = manifest.get("workspaces")
    if isinstance(workspaces, dict):
        workspaces = workspaces.get("packages")
    return _string_items(workspaces)


# [L2] Globs From Cargo.toml [workspace] members
def _cargo_member_globs(root_dir: Path) -> list[str]:
    cargo = _parse_toml_object(_read_text_or_none(root_dir / "Cargo.toml"))
    workspace = cargo.get("workspace")
    members = workspace.get("members") if isinstance(workspace, dict) else None
    return _string_items(members)


# [L2] Existing Directories Matched By The Workspace Globs (A "!" Pattern Removes Its Matches)
def _expand_workspace_globs(root_dir: Path, patterns: Sequence[str]) -> tuple[str, ...]:
    found: set[str] = set()
    excluded: set[str] = set()
    for raw in patterns:
        negated = raw.strip().startswith("!")
        usable = _usable_glob(raw.strip().removeprefix("!"))
        if usable is None:
            continue
        target = excluded if negated else found
        target.update(_matching_package_dirs(root_dir, usable))
    return tuple(sorted(found - excluded))


# [L3] Text Of One File, Or None When It Is Missing Or Not UTF-8
def _read_text_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


# [L3] Top-Level JSON Object From File Text (Empty When Missing, Malformed, Or Not An Object)
def _parse_json_object(text: str | None) -> dict[str, object]:
    if text is None:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# [L3] Top-Level TOML Table From File Text (Empty When Missing Or Malformed)
def _parse_toml_object(text: str | None) -> dict[str, object]:
    if text is None:
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


# [L3] Only The String Entries Of A Parsed List (Anything Else Yields Nothing)
def _string_items(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


# [L3] Items Of A Block-Style "- glob" List Under One Top-Level Key (Simple pnpm Form)
def _yaml_list_items(text: str | None, key: str) -> list[str]:
    if text is None:
        return []
    items: list[str] = []
    in_block = False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            in_block = line.rstrip() == f"{key}:"
            continue
        match = WORKSPACE_ITEM.match(line)
        if in_block and match:
            items.append(match.group(1))
    return items


# [L3] Trimmed Glob Relative To The Repo Root, Or None For Absolute Or Parent Paths
def _usable_glob(pattern: str) -> str | None:
    cleaned = pattern.strip().rstrip("/")
    if not cleaned or Path(cleaned).anchor or ".." in cleaned.split("/"):
        return None
    return cleaned


# [L3] Relative Posix Paths Of The Directories One Glob Matches (Skipped Directory Names Excluded)
def _matching_package_dirs(root_dir: Path, pattern: str) -> list[str]:
    dirs: list[str] = []
    for match in root_dir.glob(pattern):
        rel_parts = match.relative_to(root_dir).parts
        if match.is_dir() and not any(is_skipped_dir_name(part) for part in rel_parts):
            dirs.append("/".join(rel_parts))
    return dirs
