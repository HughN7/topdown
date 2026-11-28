"""Workspace manifests for the refactor-plan import graph (go.mod modules, Rust crate roots)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from topdown.core.graph.plan_builder import Workspace
from topdown.core.models import ParsedFile

GO_MOD_PATTERN = re.compile(r'^\s*module\s+"?([^\s"]+)"?', re.MULTILINE)


# [L0] Discover go.mod Modules And Rust Crate Roots For The Scanned Files
def discover_workspace(parsed_files: Sequence[ParsedFile], config_root: Path) -> Workspace:
    go_modules: dict[str, str] = {}
    rust_crates: set[str] = set()
    for parsed in parsed_files:
        suffix = PurePosixPath(parsed.rel_posix_path).suffix.lower()
        if suffix == ".go":
            go_modules.update(_go_module_for(parsed.rel_posix_path, config_root))
        elif suffix == ".rs":
            rust_crates.update(_rust_crates_for(parsed.rel_posix_path, config_root))
    return Workspace(go_modules, tuple(sorted(rust_crates)))


# [L2] {module root dir: module path} For The Nearest go.mod Above A Go File
def _go_module_for(rel_path: str, config_root: Path) -> dict[str, str]:
    for directory in _ancestor_dirs(rel_path):
        go_mod = config_root / directory / "go.mod"
        if not go_mod.is_file():
            continue
        try:
            match = GO_MOD_PATTERN.search(go_mod.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return {}
        return {directory: match.group(1)} if match is not None else {}
    return {}


# [L2] Rust Crate Source Roots (lib.rs/main.rs dirs and Cargo `src` dirs) Above A File
def _rust_crates_for(rel_path: str, config_root: Path) -> set[str]:
    crates: set[str] = set()
    cargo_src_found = False
    for directory in _ancestor_dirs(rel_path):
        base = config_root / directory
        if (base / "lib.rs").is_file() or (base / "main.rs").is_file():
            crates.add(directory)
        if not cargo_src_found and (base / "Cargo.toml").is_file() and (base / "src").is_dir():
            crates.add(str(PurePosixPath(directory) / "src") if directory else "src")
            cargo_src_found = True
    return crates


# [L3] Parent Directories Of A Relative POSIX Path, Nearest First, Ending With "" (the root)
def _ancestor_dirs(rel_path: str) -> list[str]:
    parent = PurePosixPath(rel_path).parent
    dirs = [str(path) for path in (parent, *parent.parents)]
    return ["" if entry == "." else entry for entry in dirs]
