"""Per-language adapter records: frozen data later tasks fill in (pure, stdlib only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

AMBIENT_PARAMS: frozenset[str] = frozenset({"cx", "window", "ctx", "context"})
ARITY_EXEMPT_DECORATORS: tuple[str, ...] = (
    "typer.command",
    "app.command",
    "click.command",
    "click.group",
    "click.option",
    "command",
    "callback",
    "group",
    "tauri::command",
)


@dataclass(frozen=True)
class LanguageAdapter:
    name: str
    test_path_globs: tuple[str, ...] = ()
    test_item_attrs: tuple[str, ...] = ()
    test_container_bases: tuple[str, ...] = ()
    io_calls: tuple[str, ...] = ()
    ambient_params: frozenset[str] = AMBIENT_PARAMS
    arity_exempt_decorators: tuple[str, ...] = ARITY_EXEMPT_DECORATORS
    order_domains: Literal["free", "free+methods", "prototypes", "containers"] = "free+methods"
    entry_statement_nodes: frozenset[str] = frozenset()
    ui_builder_calls: frozenset[str] = frozenset()
    ui_builder_attrs: frozenset[str] = frozenset()
    lifecycle_names: frozenset[str] = frozenset()


_JS_ENTRY_STATEMENTS = frozenset(
    {
        "expression_statement",
        "if_statement",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "try_statement",
        "export_statement",
    }
)
# CANON-02/io-call names for TS/TSX/JS. `new Date()` (no arguments) is a NEW_CALL role, not a name.
_JS_IO_CALLS: tuple[str, ...] = (
    "fetch",
    "Bun.*",
    "chrome.*",
    "browser.*",
    "document.*",
    "window.*",
    "localStorage.*",
    "indexedDB.*",
    "navigator.*",
    "WebSocket",
    "Date.now",
    "Math.random",
    "crypto.randomUUID",
    "setTimeout",
    "setInterval",
    "console.*",
    "invoke",
    "import",
)

ADAPTERS: dict[str, LanguageAdapter] = {
    "python": LanguageAdapter(
        name="python",
        io_calls=(
            "open",
            "print",
            "input",
            "os.environ",
            "os.getenv",
            "time.time",
            "time.sleep",
            "datetime.now",
            "datetime.utcnow",
            "date.today",
            "random.*",
            "uuid.uuid4",
            "logging.*",
        ),
        entry_statement_nodes=frozenset(
            {
                "expression_statement",
                "if_statement",
                "for_statement",
                "while_statement",
                "with_statement",
                "try_statement",
                "match_statement",
            }
        ),
        lifecycle_names=frozenset({"__init__", "__new__", "__del__", "__post_init__"}),
    ),
    "typescript": LanguageAdapter(
        name="typescript",
        io_calls=_JS_IO_CALLS,
        entry_statement_nodes=_JS_ENTRY_STATEMENTS,
        lifecycle_names=frozenset({"constructor"}),
    ),
    "tsx": LanguageAdapter(
        name="tsx",
        io_calls=_JS_IO_CALLS,
        entry_statement_nodes=_JS_ENTRY_STATEMENTS,
        lifecycle_names=frozenset({"constructor"}),
    ),
    "javascript": LanguageAdapter(
        name="javascript",
        io_calls=_JS_IO_CALLS,
        entry_statement_nodes=_JS_ENTRY_STATEMENTS,
        lifecycle_names=frozenset({"constructor"}),
    ),
    "rust": LanguageAdapter(
        name="rust",
        io_calls=(
            "std::fs::*",
            "std::net::*",
            "std::process::*",
            "std::env::*",
            "SystemTime::now",
            "Instant::now",
            "std::time::SystemTime::now",
            "std::time::Instant::now",
            "println",
            "eprintln",
            "print",
            "eprint",
            "dbg",
        ),
        test_path_globs=("**/*_test.rs", "**/*_tests.rs", "tests/**", "benches/**"),
        test_item_attrs=("test", "bench"),
        ui_builder_calls=frozenset({"when", "when_some", "map"}),
        lifecycle_names=frozenset({"new", "default", "drop"}),
    ),
    "swift": LanguageAdapter(
        name="swift",
        io_calls=("FileManager.*", "URLSession.*", "Date", "Date.now", "print", "UserDefaults.*"),
        test_path_globs=(
            "**/*Tests.swift",
            "Tests/**",
            "**/*Tests/**",
            "**/*UITests/**",
        ),
        test_item_attrs=("Test", "Suite"),
        test_container_bases=("XCTestCase",),
        ui_builder_attrs=frozenset({"ViewBuilder", "resultBuilder"}),
        lifecycle_names=frozenset({"init", "deinit"}),
    ),
    "go": LanguageAdapter(
        name="go",
        io_calls=("os.*", "http.*", "time.Now", "fmt.Print*", "rand.*"),
    ),
    "c": LanguageAdapter(
        name="c",
        order_domains="prototypes",
        test_path_globs=("**/test_*.c", "**/*_test.c", "**/*_kunit.c", "tools/testing/**"),
        io_calls=(
            "printf",
            "fprintf",
            "fopen",
            "read",
            "write",
            "open",
            "socket",
            "malloc",
            "free",
            "time",
            "rand",
        ),
    ),
    "zig": LanguageAdapter(
        name="zig",
        ambient_params=frozenset({"alloc", "allocator"}),
        order_domains="containers",
        entry_statement_nodes=frozenset({"comptime_declaration"}),
        lifecycle_names=frozenset({"init", "deinit"}),
        io_calls=("std.fs.*", "std.net.*", "std.process.*", "std.time.*", "std.debug.print"),
    ),
}


# [L0] Resolve A Language's Adapter By Name, Defaulting To Bare Record
def adapter_for(language: str) -> LanguageAdapter:
    return ADAPTERS.get(language, LanguageAdapter(name=language))
