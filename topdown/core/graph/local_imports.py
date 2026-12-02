"""Local-import dependency graph built from already-parsed files (zero file I/O)."""

from __future__ import annotations

import posixpath

from topdown.core.graph.import_resolvers import ResolverContext, resolver_for
from topdown.core.graph.paths import ancestors
from topdown.core.ir.nodes import node_text
from topdown.core.models import ParsedBlock, ParsedFile
from topdown.core.ts_node import TreeSitterNode


# [L0] Build The Intra-Repo Local Import Graph (rel-posix path -> sorted dependency paths)
def build_local_import_graph(
    parsed_files: tuple[ParsedFile, ...],
    *,
    go_modules: dict[str, str],
    rust_crates: tuple[str, ...],
    python_roots: tuple[str, ...] = ("",),
) -> dict[str, tuple[str, ...]]:
    ctx = build_resolver_context(parsed_files, go_modules, rust_crates, python_roots=python_roots)
    graph: dict[str, tuple[str, ...]] = {}
    for parsed in parsed_files:
        deps: set[str] = set()
        for lang_name, token in collect_import_tokens(parsed):
            resolver = resolver_for(lang_name)
            matches = resolver(token, parsed.rel_posix_path, ctx) if resolver is not None else ()
            deps.update(target for target in matches if target != parsed.rel_posix_path)
        graph[parsed.rel_posix_path] = tuple(sorted(deps))
    return graph


# [L1] Collect `(language, import_target)` Tokens For One File
def collect_import_tokens(parsed: ParsedFile) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    for block in parsed.blocks:
        lang = block.spec.name
        tokens.extend((lang, target) for _, target in block.imports)
        if lang == "rust":
            tokens.extend(("rust", f"mod:{name}") for name in block.inline_mods)
        elif lang == "python":
            tokens.extend(("python", target) for target in _python_from_tokens(block))
    return tokens


# [L2] Workspace Resolver Index From Scanned Files And Caller-Supplied Manifests
def build_resolver_context(
    parsed_files: tuple[ParsedFile, ...],
    go_modules: dict[str, str],
    rust_crates: tuple[str, ...],
    *,
    python_roots: tuple[str, ...],
) -> ResolverContext:
    paths = tuple(parsed.rel_posix_path for parsed in parsed_files)
    files = frozenset(paths)
    go_dirs: dict[str, list[str]] = {}
    swift_dirs: dict[str, list[str]] = {}
    for path in paths:
        suffix = posixpath.splitext(path)[1].lower()
        if suffix == ".go" and not path.endswith("_test.go"):
            go_dirs.setdefault(posixpath.dirname(path), []).append(path)
        elif suffix == ".swift":
            swift_dirs.setdefault(posixpath.basename(posixpath.dirname(path)), []).append(path)
    return ResolverContext(
        files=files,
        go_modules=go_modules,
        go_dir_files={dir_path: tuple(items) for dir_path, items in go_dirs.items()},
        rust_crates=tuple(sorted(set(rust_crates) | _inferred_rust_crates(paths, files))),
        swift_dirs={name: tuple(items) for name, items in swift_dirs.items()},
        svelte_lib_roots=_svelte_lib_roots(paths),
        python_roots=python_roots,
    )


# [L3] Rust Crate Roots Inferred From Scanned lib.rs/main.rs Files
def _inferred_rust_crates(paths: tuple[str, ...], files: frozenset[str]) -> set[str]:
    rust_dirs = [posixpath.dirname(path) for path in paths if path.lower().endswith(".rs")]
    rust_ancestors: set[str] = set()
    for directory in rust_dirs:
        rust_ancestors.update(ancestors(directory))
    return {
        anc
        for anc in rust_ancestors
        if posixpath.join(anc, "lib.rs") in files or posixpath.join(anc, "main.rs") in files
    }


# [L3] `(owner_dir, owner/src/lib)` Pairs For Every `src/lib` Directory Holding A Scanned File
def _svelte_lib_roots(paths: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    roots: set[tuple[str, str]] = set()
    for path in paths:
        parts = path.split("/")[:-1]
        roots.update(
            ("/".join(parts[:idx]), "/".join(parts[: idx + 2]))
            for idx in range(len(parts) - 1)
            if parts[idx : idx + 2] == ["src", "lib"]
        )
    return tuple(sorted(roots))


# [L2] Python `from mod import sym` Tokens Expanded To `mod.sym`
def _python_from_tokens(block: ParsedBlock) -> list[str]:
    stack = [block.root_node]
    statements: list[TreeSitterNode] = []
    while stack:
        node = stack.pop()
        if node.type == "import_from_statement":
            statements.append(node)
        else:
            stack.extend(node.named_children)
    out: list[str] = []
    for stmt in statements:
        mod_node = stmt.child_by_field_name("module_name")
        if mod_node is None:
            continue
        mod_text = node_text(block.source_bytes, mod_node).strip()
        joiner = "" if mod_text.endswith(".") else "."
        out.extend(f"{mod_text}{joiner}{sym}" for sym in _imported_names(stmt, block.source_bytes))
    return out


# [L3] Imported Symbol Names (excluding `*`) For One from-import Statement
def _imported_names(stmt: TreeSitterNode, source_bytes: bytes) -> list[str]:
    nodes = [
        child.child_by_field_name("name") if child.type == "aliased_import" else child
        for idx, child in enumerate(stmt.children)
        if stmt.field_name_for_child(idx) == "name"
    ]
    names = (node_text(source_bytes, node).strip() for node in nodes if node is not None)
    return [name for name in names if name and name != "*"]
