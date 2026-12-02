"""Per-language adapter records: frozen data later tasks fill in (pure, stdlib only)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, NamedTuple

from topdown.core.rule_model import Level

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
# Closures a framework requires. Each entry is `name` or `name:qualifier` (no qualifier = `any`).
# The name matches the callee's last segment (a dotted name matches trailing segments, a trailing
# `*` is a prefix). The qualifier is an extra test on the call's receiver, first argument or form
# (tests in roles/nesting.py `_QUALIFIER_TESTS`), so an own API with the same name still counts.
# A closure that passes the test starts a fresh nesting scope, like a nested function.
_SWIFT_FRAMEWORK_CLOSURE_CALLS: frozenset[str] = frozenset(
    {
        "Task",
        "Task.detached",
        "withTaskGroup",
        "withThrowingTaskGroup",
        "addTask",
        "MainActor.run",
        "withCheckedContinuation",
        "withCheckedThrowingContinuation",
        "async:queue",  # DispatchQueue.main.async, self.queue.async
        "CommandGroup",
        "CommandMenu",
        "Section",
        "ForEach",
        "task:modifier",  # a method call only (`List {}.task {}`), never a bare `task { }`
        "onAppear:modifier",
    }
)
# TCA closures restart the count only in a file that imports ComposableArchitecture (see
# `ModuleClosures`): a `.run { }` in any other file is an ordinary closure, not an effect.
_SWIFT_TCA_CLOSURE_CALLS: frozenset[str] = frozenset(
    {
        "Reduce",  # TCA `Reduce { state, action in }`: the reducer closure is a fresh scope
        "Effect.run",  # TCA `Effect.run { send in }`, written out with its type
        "run:implicit",  # TCA `return .run { send in }`: a leading-dot member, the same effect
    }
)
# SwiftUI action closures: code that runs on an event, not builder content. Inside a view body they
# restart the count and count their own nesting (the builder's flat branches stop applying). Same
# entry format as the framework list, but applied only in view bodies (see canon05_depth.py).
_SWIFT_UI_ACTION_CALLS: frozenset[str] = frozenset(
    {
        "on*:modifier",  # `.onTapGesture { }`, `.onChange(of:) { }`, `.onReceive(p) { }`
        "Button:trailing",  # `Button { action } label: { }`: the unlabelled closure, not `label:`
        "*:action",  # `Button(action: { }) { label }`: a closure filling the `action:` argument
    }
)
# Rust: any method on a GPUI `cx` or `window` receiver takes a framework closure (`*` matches every
# name), so no name list is needed for those; the rest are runtime, `update` and builder forms.
_RUST_FRAMEWORK_CLOSURE_CALLS: frozenset[str] = frozenset(
    {
        "*:cx",  # cx.new(..), cx.subscribe(&e, |..| ..), window.on_next_frame(..), self.cx.x(..)
        "spawn:context",  # std::thread::spawn, thread::spawn, tokio::spawn
        "update:update",  # entity.update(cx, ..), entity.update(&mut cx, ..)
        "update_in:update",
        "on_*:builder",  # div().id(..).on_click(..)
    }
)


class ModuleClosures(NamedTuple):
    """Framework closure entries (same format as `framework_closure_calls`) that apply only in a
    file that imports `module`, or sits in that module's own `Sources/<module>/` directory."""

    module: str
    entries: frozenset[str]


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
    ui_action_calls: frozenset[str] = frozenset()
    framework_closure_calls: frozenset[str] = frozenset()
    module_gated_closure_calls: tuple[ModuleClosures, ...] = ()
    lifecycle_names: frozenset[str] = frozenset()
    arity_remedy: str = "group extras into a struct or named inputs"
    escape_bag_remedy: str = "use a named domain type"
    outline_members: bool = False
    guard_remedy: str = "invert the condition, return early and un-indent the body"
    # Per-language default levels (rule key -> level) that sit under the user's config. Only for
    # rules whose advice is imperative-biased (CANON-05/recursion, LLM-03/single-char,
    # CANON-03/escape-bag). Empty for every language today.
    default_rule_levels: Mapping[str, Level] = field(default_factory=lambda: MappingProxyType({}))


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
        arity_remedy="use keyword-only '*' or named inputs",
        escape_bag_remedy=(
            "use a dataclass or TypedDict, or dict[str, object] with explicit narrowing"
        ),
        outline_members=True,
    ),
    "typescript": LanguageAdapter(
        name="typescript",
        io_calls=_JS_IO_CALLS,
        entry_statement_nodes=_JS_ENTRY_STATEMENTS,
        lifecycle_names=frozenset({"constructor"}),
        arity_remedy="group extras into a destructured options object",
        escape_bag_remedy="use an interface or type alias, or unknown with explicit narrowing",
        outline_members=True,
    ),
    "tsx": LanguageAdapter(
        name="tsx",
        io_calls=_JS_IO_CALLS,
        entry_statement_nodes=_JS_ENTRY_STATEMENTS,
        lifecycle_names=frozenset({"constructor"}),
        arity_remedy="group extras into a destructured options object",
        escape_bag_remedy="use an interface or type alias, or unknown with explicit narrowing",
        outline_members=True,
    ),
    "javascript": LanguageAdapter(
        name="javascript",
        io_calls=_JS_IO_CALLS,
        entry_statement_nodes=_JS_ENTRY_STATEMENTS,
        lifecycle_names=frozenset({"constructor"}),
        arity_remedy="group extras into a destructured options object",
        escape_bag_remedy="use an interface or type alias, or unknown with explicit narrowing",
        outline_members=True,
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
        framework_closure_calls=_RUST_FRAMEWORK_CLOSURE_CALLS,
        lifecycle_names=frozenset({"new", "default", "drop"}),
        arity_remedy="group extras into a struct or builder",
        escape_bag_remedy="use a struct or enum (serde_json::Value for open JSON)",
        outline_members=True,
        guard_remedy="return early (let ... else { return } for an if let) and un-indent the body",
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
        ui_action_calls=_SWIFT_UI_ACTION_CALLS,
        framework_closure_calls=_SWIFT_FRAMEWORK_CLOSURE_CALLS,
        module_gated_closure_calls=(
            ModuleClosures("ComposableArchitecture", _SWIFT_TCA_CLOSURE_CALLS),
        ),
        lifecycle_names=frozenset({"init", "deinit"}),
        arity_remedy="group extras into a struct",
        escape_bag_remedy="use a struct, enum or protocol (Codable for decoded payloads)",
        outline_members=True,
        guard_remedy="use guard ... else { return } and un-indent the body",
    ),
    "go": LanguageAdapter(
        name="go",
        io_calls=("os.*", "http.*", "time.Now", "fmt.Print*", "rand.*"),
        arity_remedy="group extras into an options struct",
        escape_bag_remedy="use a struct or a small interface",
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
