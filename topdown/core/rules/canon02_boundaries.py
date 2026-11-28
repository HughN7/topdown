"""CANON-02: pure-core import boundaries and exhaustive directory mapping (file-level, opt-in)."""

from __future__ import annotations

import re

from topdown.core.config import TopdownConfig, is_rule_enabled
from topdown.core.models import (
    TEST_PATH_PATTERN,
    ParsedBlock,
    ParsedFile,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.rules.rule_types import FileRule

SEGMENT_SPLIT = re.compile(r"[/.:\\]+")
DRIVE_PATTERN = re.compile(r"^[A-Za-z]:")
IGNORED_SEGMENTS = frozenset({"crate", "self", "super"})
SOURCE_ROOTS = frozenset({"src", "lib", "app"})
IO_MESSAGE = (
    "Pure-core file imports I/O module '{target}' "
    "-> move I/O to an L0 orchestrator or adapter and pass values in."
)
SHELL_MESSAGE = (
    "Pure-core file imports shell module '{target}' "
    "-> invert dependency and pass data from L0 into pure core."
)


# [L0] Every Enabled CANON-02 Category For One File (Honors Per-Category Toggles)
def check_boundaries(parsed: ParsedFile, config: TopdownConfig) -> RuleOutcome:
    checks = (
        ("io-import", check_io_imports),
        ("shell-import", check_shell_imports),
        ("unmapped-dir", check_unmapped_dir),
    )
    found: list[Violation] = []
    for category, check in checks:
        if is_rule_enabled("CANON-02", category, config):
            found.extend(check(parsed, config).violations)
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-02/io-import: Pure-Core File Importing An I/O Module
def check_io_imports(parsed: ParsedFile, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(tuple(_import_violations(parsed, config, "io-import")), frozenset())


# [L0] CANON-02/shell-import: Pure-Core File Importing A Shell Directory's Module
def check_shell_imports(parsed: ParsedFile, config: TopdownConfig) -> RuleOutcome:
    return RuleOutcome(tuple(_import_violations(parsed, config, "shell-import")), frozenset())


# [L0] CANON-02/unmapped-dir: File Under A Directory No Boundary List Mentions
def check_unmapped_dir(parsed: ParsedFile, config: TopdownConfig) -> RuleOutcome:
    cfg = config.boundaries
    mapped = (*cfg.pure_dirs, *cfg.shell_dirs, *config.exclude_dirs)
    rel = parsed.rel_posix_path
    if not cfg.exhaustive_dirs or not mapped or _outside_root(rel) or "/" not in rel:
        return RuleOutcome((), frozenset())
    if TEST_PATH_PATTERN.search(rel) or _inside(rel, mapped):
        return RuleOutcome((), frozenset())
    directory = rel.rsplit("/", 1)[0]
    message = (
        f"Directory '{directory}' is unmapped under exhaustive_dirs = true "
        "-> add it to pure_dirs, shell_dirs, or exclude_dirs in topdown.toml."
    )
    violation = Violation(rel, 1, "CANON-02", message, category="unmapped-dir")
    return RuleOutcome((violation,), frozenset())


# [L1] Import Violations Of One Category Across Every Block Of A Pure-Core File
def _import_violations(parsed: ParsedFile, config: TopdownConfig, category: str) -> list[Violation]:
    cfg = config.boundaries
    if not _inside(parsed.rel_posix_path, cfg.pure_dirs):
        return []
    found: list[Violation] = []
    for block in parsed.blocks:
        found.extend(_block_violations(block, config, category))
    return found


# [L2] Import Violations Of One Category Within One Block
def _block_violations(block: ParsedBlock, config: TopdownConfig, category: str) -> list[Violation]:
    cfg = config.boundaries
    defaults = block.spec.default_io_imports if cfg.use_default_io_imports else ()
    banned = (*defaults, *cfg.extra_io_imports)
    shell_segments = tuple(tuple(path.split("/")) for path in cfg.shell_dirs)
    found: list[Violation] = []
    for line, target in block.imports:
        kind = "io-import" if matches_io_import(target, banned) else "shell-import"
        if kind == "shell-import" and not matches_shell_import(target, shell_segments):
            continue
        if kind == category:
            found.append(_import_violation(block, line, target, category=category))
    return found


# [L3] Build One Import Violation From Its Category
def _import_violation(block: ParsedBlock, line: int, target: str, *, category: str) -> Violation:
    template = IO_MESSAGE if category == "io-import" else SHELL_MESSAGE
    return Violation(block.file_path, line, "CANON-02", template.format(target=target), category)


# [L3] Banned I/O Module By Exact Name Or Prefix (`.`, `/`, `::` Separated)
def matches_io_import(target: str, banned_io: tuple[str, ...]) -> bool:
    return any(
        target == prefix or target.startswith((f"{prefix}.", f"{prefix}/", f"{prefix}::"))
        for prefix in banned_io
    )


# [L3] Import Whose Path Segments Contain A Shell Directory (Or Its Source-Root-Less Tail)
def matches_shell_import(target: str, shell_segments: tuple[tuple[str, ...], ...]) -> bool:
    segments = tuple(
        seg for seg in SEGMENT_SPLIT.split(target) if seg and seg not in IGNORED_SEGMENTS
    )
    needles = [needle for needle in shell_segments if needle]
    needles += [
        needle[1:] for needle in shell_segments if len(needle) > 1 and needle[0] in SOURCE_ROOTS
    ]
    windows = {
        segments[idx : idx + len(needle)]
        for needle in needles
        for idx in range(len(segments) - len(needle) + 1)
    }
    return bool(segments) and any(needle in windows for needle in needles)


# [L3] Relative POSIX Path Equals Or Lies Under One Of The Directory Prefixes
def _inside(rel_posix: str, prefixes: tuple[str, ...]) -> bool:
    return any(
        prefix and (rel_posix == prefix or rel_posix.startswith(f"{prefix}/"))
        for prefix in prefixes
    )


# [L3] Path Fell Outside The Config Root (Parent Escape Or Absolute)
def _outside_root(rel_posix: str) -> bool:
    escaped = rel_posix.startswith(("../", "/")) or rel_posix == ".."
    return escaped or DRIVE_PATTERN.match(rel_posix) is not None


# [L3] io-import Can Fire Only When pure_dirs Is Declared
def _io_active(config: TopdownConfig) -> bool:
    return bool(config.boundaries.pure_dirs)


# [L3] shell-import Needs Both pure_dirs And shell_dirs
def _shell_active(config: TopdownConfig) -> bool:
    return bool(config.boundaries.pure_dirs) and bool(config.boundaries.shell_dirs)


# [L3] unmapped-dir Needs exhaustive_dirs With At Least One Mapped Directory
def _unmapped_active(config: TopdownConfig) -> bool:
    cfg = config.boundaries
    return cfg.exhaustive_dirs and bool((*cfg.pure_dirs, *cfg.shell_dirs, *config.exclude_dirs))


FILE_RULES: tuple[FileRule, ...] = (
    FileRule(RuleSpec("CANON-02", "io-import"), check_io_imports, _io_active),
    FileRule(RuleSpec("CANON-02", "shell-import"), check_shell_imports, _shell_active),
    FileRule(RuleSpec("CANON-02", "unmapped-dir"), check_unmapped_dir, _unmapped_active),
)
