"""Per-language local-import resolvers over a pure string-path workspace index (zero I/O)."""

from __future__ import annotations

import posixpath
from collections.abc import Callable
from typing import NamedTuple

from topdown.core.graph.paths import join_path, norm_path

TS_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".svelte")
JS_TO_TS_SWAP = {
    ".js": (".ts", ".tsx"),
    ".jsx": (".tsx", ".ts"),
    ".mjs": (".ts",),
    ".cjs": (".ts",),
}


class ResolverContext(NamedTuple):
    """Workspace lookup maps; every path is a config-root-relative POSIX string ('' is the root)."""

    files: frozenset[str]
    go_modules: dict[str, str]
    go_dir_files: dict[str, tuple[str, ...]]
    rust_crates: tuple[str, ...]
    swift_dirs: dict[str, tuple[str, ...]]
    svelte_lib_roots: tuple[tuple[str, str], ...]
    python_roots: tuple[str, ...] = ("",)


class RustSearchRoot(NamedTuple):
    """Base directory and relative module path segments for Rust import lookup."""

    base_dir: str
    segments: tuple[str, ...]


ImportResolver = Callable[[str, str, ResolverContext], tuple[str, ...]]


# [L1] Resolver Table Keyed By Language Name
def resolver_for(lang_name: str) -> ImportResolver | None:
    table: dict[str, ImportResolver] = {
        "python": resolve_python_import,
        "typescript": resolve_ts_import,
        "tsx": resolve_ts_import,
        "javascript": resolve_ts_import,
        "rust": resolve_rust_import,
        "go": resolve_go_import,
        "swift": resolve_swift_import,
    }
    return table.get(lang_name)


# [L2] Resolve Python Relative And Dotted Module Imports
def resolve_python_import(token: str, file_path: str, ctx: ResolverContext) -> tuple[str, ...]:
    stripped = token.lstrip(".")
    dot_count = len(token) - len(stripped)
    parts = [part for part in stripped.split(".") if part]
    if dot_count > 0:
        base_dir = posixpath.dirname(file_path)
        for _ in range(dot_count - 1):
            base_dir = posixpath.dirname(base_dir)
        candidates = _py_candidates(join_path(base_dir, *parts))
    elif parts:
        roots = dict.fromkeys((*ctx.python_roots, _package_root(file_path, ctx.files)))
        candidates = [cand for root in roots for cand in _py_candidates(join_path(root, *parts))]
    else:
        return ()
    return _first_match(candidates, ctx.files)


# [L2] Resolve Relative `./`, `../`, And SvelteKit `$lib/` Imports
def resolve_ts_import(token: str, file_path: str, ctx: ResolverContext) -> tuple[str, ...]:
    if token.startswith(("./", "../")) or token in {".", ".."}:
        bases = [norm_path(posixpath.join(posixpath.dirname(file_path), token))]
    elif token.startswith("$lib/"):
        sub_path = token[len("$lib/") :]
        bases = [
            norm_path(posixpath.join(root, sub_path))
            for owner, root in ctx.svelte_lib_roots
            if _owns(owner, file_path)
        ]
    else:
        return ()
    candidates = [cand for base in bases for cand in _ts_candidates(base)]
    return _first_match(candidates, ctx.files)


# [L2] Resolve Rust `mod`, `crate::`, `self::`, And `super::` Imports
def resolve_rust_import(token: str, file_path: str, ctx: ResolverContext) -> tuple[str, ...]:
    stem = posixpath.splitext(posixpath.basename(file_path))[0]
    parent = posixpath.dirname(file_path)
    mod_base = parent if stem in {"lib", "main", "mod"} else join_path(parent, stem)
    roots = _rust_roots(token, mod_base, ctx)
    candidates = [
        cand
        for root in roots
        for length in range(len(root.segments), 0, -1)
        for cand in _rs_candidates(join_path(root.base_dir, *root.segments[:length]))
    ]
    return _first_match(candidates, ctx.files)


# [L2] Resolve Go go.mod Module Imports To Non-Test .go Files
def resolve_go_import(token: str, file_path: str, ctx: ResolverContext) -> tuple[str, ...]:
    mod_root = _nearest_go_root(posixpath.dirname(file_path), ctx.go_modules)
    if mod_root is None:
        return ()
    mod_path = ctx.go_modules[mod_root]
    if token == mod_path:
        target_dir = mod_root
    elif token.startswith(f"{mod_path}/"):
        target_dir = norm_path(join_path(mod_root, token[len(mod_path) + 1 :]))
    else:
        return ()
    return ctx.go_dir_files.get(target_dir, ())


# [L2] Resolve Conservative Swift Local Target Directory Imports
def resolve_swift_import(token: str, file_path: str, ctx: ResolverContext) -> tuple[str, ...]:
    own_dir = posixpath.dirname(file_path)
    return tuple(
        target_file
        for target_file in ctx.swift_dirs.get(token, ())
        if posixpath.dirname(target_file) != own_dir
    )


# [L3] Rust Search Roots For One Import Token
def _rust_roots(token: str, mod_base: str, ctx: ResolverContext) -> list[RustSearchRoot]:
    skip = {"self", "*"}
    if token.startswith("mod:"):
        return [RustSearchRoot(mod_base, (token[4:],))]
    if token.startswith("crate::"):
        segs = tuple(seg for seg in token[len("crate::") :].split("::") if seg and seg not in skip)
        return [RustSearchRoot(crate_dir, segs) for crate_dir in ctx.rust_crates]
    if token.startswith("self::"):
        return [
            RustSearchRoot(
                mod_base,
                tuple(seg for seg in token[len("self::") :].split("::") if seg and seg not in skip),
            )
        ]
    if token.startswith("super::"):
        rest, parent_dir = token, mod_base
        while rest.startswith("super::"):
            parent_dir = posixpath.dirname(parent_dir)
            rest = rest[len("super::") :]
        return [
            RustSearchRoot(
                parent_dir, tuple(seg for seg in rest.split("::") if seg and seg not in skip)
            )
        ]
    return []


# [L3] Candidate Paths For A TS/JS/Svelte Base Path
def _ts_candidates(base: str) -> list[str]:
    suffix = posixpath.splitext(base)[1].lower()
    swaps = JS_TO_TS_SWAP.get(suffix, ())
    stem = base[: -len(suffix)] if suffix else base
    out = [base]
    out.extend(f"{stem}{ext}" for ext in swaps)
    out.extend(f"{base}{ext}" for ext in TS_JS_EXTENSIONS)
    out.extend(join_path(base, f"index{ext}") for ext in TS_JS_EXTENSIONS)
    return out


# [L3] Candidate Paths For A Python Module Base
def _py_candidates(base: str) -> list[str]:
    return (
        [f"{base}.py", join_path(base, "__init__.py")] if base else [join_path(base, "__init__.py")]
    )


# [L3] Candidate Paths For A Rust Module Base
def _rs_candidates(base: str) -> list[str]:
    return [f"{base}.rs", join_path(base, "mod.rs")]


# [L3] Highest Package Directory Without A Parent __init__.py
def _package_root(file_path: str, files: frozenset[str]) -> str:
    pkg_root = posixpath.dirname(file_path)
    while pkg_root and join_path(pkg_root, "__init__.py") in files:
        pkg_root = posixpath.dirname(pkg_root)
    return pkg_root


# [L3] Nearest Ancestor Directory That Is A Registered go.mod Root
def _nearest_go_root(directory: str, go_modules: dict[str, str]) -> str | None:
    current = directory
    while True:
        if current in go_modules:
            return current
        if not current:
            return None
        current = posixpath.dirname(current)


# [L3] First Candidate That Is A Scanned File
def _first_match(candidates: list[str], files: frozenset[str]) -> tuple[str, ...]:
    return next(((cand,) for cand in candidates if cand in files), ())


# [L3] Does The Owner Directory Contain The File
def _owns(owner: str, file_path: str) -> bool:
    return not owner or file_path.startswith(f"{owner}/")
