"""Repository scanning for `topdown init`: languages, zones, boundary candidates, and findings."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from topdown.core.models import ParsedBlock, ParsedFile, RuleSpec
from topdown.core.report.level_proposal import UNLINKED_TODO_KEY, propose_levels
from topdown.core.testing_scope import is_test_path
from topdown.shell.discovery import is_skipped_dir_name
from topdown.shell.runner import evaluate_session, relative_posix, scan_paths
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
class FindingScan:
    """Rule-engine findings over the discovered sources: per-key counts, code size, test share."""

    file_count: int = 0
    test_file_count: int = 0
    test_dirs: tuple[str, ...] = ()
    kloc: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)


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
        source_dirs=dirs,
        candidate_pure_dirs=tuple(name for name in dirs if hint_of(name) == "pure"),
        candidate_shell_dirs=tuple(name for name in dirs if hint_of(name) == "shell"),
        findings=scan_findings(root_dir),
    )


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
    code_lines = sum(_code_lines_of(parsed) for parsed in session.parsed)
    return FindingScan(
        file_count=len(root_rel),
        test_file_count=len(test_paths),
        test_dirs=test_dirs_of(test_paths),
        kloc=code_lines / 1000,
        counts=dict(counts),
    )


# [L2] Levels Proposed For This Repo From Its Scan (Dense Block Rules Warn, Plain TODOs Off)
def proposed_levels(scan: RepoScan) -> dict[str, str]:
    findings = scan.findings
    return propose_levels(
        findings.counts,
        findings.kloc,
        has_plain_todos=findings.counts.get(UNLINKED_TODO_KEY, 0) > 0,
    )


# [L3] Parent Directories Of The Test-Classified Files, Sorted And De-Duplicated
def test_dirs_of(test_paths: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({PurePosixPath(path).parent.as_posix() for path in test_paths}))


# [L2] Non-Blank, Non-Comment Lines Across One Parsed File's Blocks
def _code_lines_of(parsed: ParsedFile) -> int:
    return sum(_block_code_lines(block) for block in parsed.blocks)


# [L3] Non-Blank, Non-Comment Lines Of One Parsed Block
def _block_code_lines(block: ParsedBlock) -> int:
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
    parts = [part for raw in raw_dirs for part in raw.split(",")]
    slashed = [part.strip().replace("\\", "/").removesuffix("/**") for part in parts]
    cleaned = [entry.strip("/").removeprefix("./") for entry in slashed]
    return tuple(dict.fromkeys(entry for entry in cleaned if entry))
