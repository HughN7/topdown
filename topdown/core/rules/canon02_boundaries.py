"""CANON-02: pure-core import boundaries and exhaustive directory mapping (file-level, opt-in)."""

from __future__ import annotations

import re

from topdown.core.boundary_match import ImportVerdict, classify_import, owned_by
from topdown.core.config import TopdownConfig, is_rule_enabled
from topdown.core.models import (
    ParsedBlock,
    ParsedFile,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.rules.layer_entry import entry_covers
from topdown.core.rules.rule_types import FileRule
from topdown.core.specs import matches_io_import
from topdown.core.testing_scope import is_test_path

DRIVE_PATTERN = re.compile(r"^[A-Za-z]:")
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
    if not _inside(parsed.rel_posix_path, config.boundaries.pure_dirs):
        return RuleOutcome((), frozenset())
    found: list[Violation] = []
    for block in parsed.blocks:
        found.extend(_io_hits(block, config))
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-02/shell-import: Pure-Core File Importing A Shell Directory's Module
def check_shell_imports(parsed: ParsedFile, config: TopdownConfig) -> RuleOutcome:
    cfg = config.boundaries
    if not owned_by(parsed.rel_posix_path, cfg.pure_dirs, cfg.shell_dirs):
        return RuleOutcome((), frozenset())
    found: list[Violation] = []
    for block in parsed.blocks:
        found.extend(_shell_hits(block, config))
    return RuleOutcome(tuple(found), frozenset())


# [L0] CANON-02/unmapped-dir: File Under A Directory No Boundary List Mentions
def check_unmapped_dir(parsed: ParsedFile, config: TopdownConfig) -> RuleOutcome:
    cfg = config.boundaries
    mapped = (*cfg.pure_dirs, *cfg.shell_dirs, *config.exclude_dirs)
    covered = (*cfg.pure_dirs, *cfg.shell_dirs)
    rel = parsed.rel_posix_path
    excluded_literal = any(
        rel == entry or rel.startswith(f"{entry}/") for entry in config.exclude_dirs
    )
    # Path fell outside the config root: parent escape or absolute (incl. drive letter).
    outside_root = (
        rel.startswith(("../", "/")) or rel == ".." or DRIVE_PATTERN.match(rel) is not None
    )
    if not cfg.exhaustive_dirs or not mapped or outside_root or "/" not in rel:
        return RuleOutcome((), frozenset())
    if is_test_path(rel, config) or _inside(rel, covered) or excluded_literal:
        return RuleOutcome((), frozenset())
    directory = rel.rsplit("/", 1)[0]
    message = (
        f"Directory '{directory}' is unmapped under exhaustive_dirs = true "
        "-> add it to pure_dirs, shell_dirs, or exclude_dirs in topdown.toml."
    )
    violation = Violation(rel, 1, "CANON-02", message, category="unmapped-dir")
    return RuleOutcome((violation,), frozenset())


# [L1] How Many Imports The Shell-Import Rule Could Not Tell Apart In One File It Judges
def count_unchecked_imports(parsed: ParsedFile, config: TopdownConfig) -> int:
    cfg = config.boundaries
    if not (shell_active(config) and is_rule_enabled("CANON-02", "shell-import", config)):
        return 0
    if not owned_by(parsed.rel_posix_path, cfg.pure_dirs, cfg.shell_dirs):
        return 0
    unchecked = 0
    for block in parsed.blocks:
        targets = [target for _line, target in _non_io_imports(block, config)]
        unchecked += sum(1 for target in targets if _verdict(block, config, target) == "unchecked")
    return unchecked


# [L2] I/O Imports Of One Block
def _io_hits(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    cfg = config.boundaries
    defaults = block.spec.default_io_imports if cfg.use_default_io_imports else ()
    banned = (*defaults, *cfg.extra_io_imports)
    found: list[Violation] = []
    for line, target in block.imports:
        if matches_io_import(target, banned):
            message = IO_MESSAGE.format(target=target)
            found.append(Violation(block.file_path, line, "CANON-02", message, "io-import"))
    return found


# [L2] Shell-Directory Imports Of One Block (Imports That Are Not I/O Modules)
def _shell_hits(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    found: list[Violation] = []
    for line, target in _non_io_imports(block, config):
        if _verdict(block, config, target) == "inside":
            message = SHELL_MESSAGE.format(target=target)
            found.append(Violation(block.file_path, line, "CANON-02", message, "shell-import"))
    return found


# [L3] The Imports Of One Block That Are Not I/O Modules
def _non_io_imports(block: ParsedBlock, config: TopdownConfig) -> list[tuple[int, str]]:
    cfg = config.boundaries
    defaults = block.spec.default_io_imports if cfg.use_default_io_imports else ()
    banned = (*defaults, *cfg.extra_io_imports)
    return [(line, tgt) for line, tgt in block.imports if not matches_io_import(tgt, banned)]


# [L3] One Import Against shell_dirs; A Deeper pure_dirs Entry Wins Back Its Own Subfolder
def _verdict(block: ParsedBlock, config: TopdownConfig, target: str) -> ImportVerdict:
    cfg = config.boundaries
    return classify_import(
        block.spec.name, block.file_path, target, cfg.shell_dirs, rivals=cfg.pure_dirs
    )


# [L3] Relative POSIX Path Equals Or Lies Under One Of The Declared Entries
def _inside(rel_posix: str, prefixes: tuple[str, ...]) -> bool:
    return any(entry_covers(prefix, rel_posix) for prefix in prefixes)


# [L3] io-import Can Fire Only When pure_dirs Is Declared
def io_active(config: TopdownConfig) -> bool:
    return bool(config.boundaries.pure_dirs)


# [L3] shell-import Needs Both pure_dirs And shell_dirs
def shell_active(config: TopdownConfig) -> bool:
    return bool(config.boundaries.pure_dirs) and bool(config.boundaries.shell_dirs)


# [L3] unmapped-dir Needs exhaustive_dirs With At Least One Mapped Directory
def unmapped_active(config: TopdownConfig) -> bool:
    cfg = config.boundaries
    return cfg.exhaustive_dirs and bool((*cfg.pure_dirs, *cfg.shell_dirs, *config.exclude_dirs))


FILE_RULES: tuple[FileRule, ...] = (
    FileRule(RuleSpec("CANON-02", "io-import"), check_io_imports, io_active),
    FileRule(RuleSpec("CANON-02", "shell-import"), check_shell_imports, shell_active),
    FileRule(RuleSpec("CANON-02", "unmapped-dir"), check_unmapped_dir, unmapped_active),
)
