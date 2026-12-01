"""LLM-02 wave 9: Swift forced casts, Task-dropped `try?`, and Option-typed `Err(_) => None`."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source

SWIFT_PATH = "Sources/App/Cast.swift"
RUST_PATH = "src/opt.rs"


# [L0] Line Numbers Of One LLM-02 Category In One Source
def _lines(source: str, path: str, category: str) -> list[int]:
    return [
        v.line for v in check_source(source, path) if v.rule == "LLM-02" and v.category == category
    ]


class SwiftForcedCastTests(unittest.TestCase):
    # [L0] A forced cast traps at runtime just like a force-unwrap, so it is reported the same way
    def test_as_bang_is_panic_unwrap(self) -> None:
        source = "func unwrap(value: Any) -> Int {\n    return value as! Int\n}\n"
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [2])

    # [L0] A forced cast to an optional with a nil-coalescing default still traps on a wrong type
    def test_as_bang_optional_target_with_default_is_flagged(self) -> None:
        source = (
            "func options(store: Store) -> [String: Any] {\n"
            "    let raw = store.options as! [String: Any]? ?? [:]\n"
            "    return raw\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [2])

    # [L0] Conditional casts (`as?`) and plain casts (`as`) never trap, so they are not reported
    def test_as_question_and_plain_as_are_not_forced(self) -> None:
        source = (
            "func kinds(x: Any, s: String) -> Int? {\n"
            "    let a = x as? Int\n"
            "    let b = s as String\n"
            "    return a\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [])

    # [L0] Test paths are skipped for a forced cast, as they are for `!`
    def test_as_bang_in_test_path_skipped(self) -> None:
        source = "func unwrap(value: Any) -> Int {\n    return value as! Int\n}\n"
        self.assertEqual(_lines(source, "Tests/AppTests/CastTests.swift", "panic-unwrap"), [])

    # [L0] A cast of an all-literal call is exempt, the same static-invariant rule `!` has
    def test_as_bang_on_literal_call_is_a_static_invariant(self) -> None:
        source = (
            "import Foundation\n"
            'let kind = NSClassFromString("CAEmitterBehavior") as! NSObject.Type\n'
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "panic-unwrap"), [])


class SwiftTaskTryOptionalTests(unittest.TestCase):
    # [L0] A `try?` that is the lone statement of a `Task { }` whose handle is dropped is discarded
    def test_task_statement_discards_its_try_optional(self) -> None:
        source = "func run() {\n    Task {\n        try? await save()\n    }\n}\n"
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [3])

    # [L0] `Task.detached { }` is the same fire-and-forget shape
    def test_detached_task_statement_discards_its_try_optional(self) -> None:
        source = "func run() {\n    Task.detached {\n        try? await save()\n    }\n}\n"
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [3])

    # [L0] A lone Task inside a SwiftUI callback (`onAppear`) drops its handle the same way
    def test_task_inside_a_view_callback_discards_its_try_optional(self) -> None:
        source = (
            "func load(view: Feed) {\n    view.onAppear {\n"
            "        Task {\n            try? await fetchNextPage()\n        }\n    }\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [4])

    # [L0] `_ = Task { try? await x() }` throws the handle away, so the error is discarded
    def test_underscore_assigned_task_discards_its_try_optional(self) -> None:
        source = "func run() {\n    _ = Task { try? await save() }\n}\n"
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [2])

    # [L0] A kept Task handle (bound, reassigned, returned or awaited for `.value`) is the caller's
    def test_kept_task_handle_is_left_to_the_caller(self) -> None:
        source = (
            "func bound() {\n"
            "    let handle = Task { try? await save() }\n"
            "    handle.cancel()\n}\n"
            "var current: Task<Void, Never>?\n"
            "func rebind(model: Model) {\n"
            "    current = Task { try? await save() }\n}\n"
            "func start() -> Task<Void, Never> {\n"
            "    Task { try? await save() }\n}\n"
            "func awaited() async -> Void? {\n"
            "    return await Task { try? await load() }.value\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [])

    # [L0] The existing `try? await Task.sleep` exemption still holds for a lone Task statement
    def test_task_sleep_only_closure_stays_exempt(self) -> None:
        source = (
            "func tick() {\n    Task {\n        try? await Task.sleep(nanoseconds: 2)\n    }\n}\n"
        )
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [])

    # [L0] A Task body with more than one statement keeps its existing report (the `try?` is a
    # discarded statement either way)
    def test_multi_statement_task_body_is_unchanged(self) -> None:
        source = "func run() {\n    Task {\n        try? await save()\n        log()\n    }\n}\n"
        self.assertEqual(_lines(source, SWIFT_PATH, "default-fallback"), [3])


class RustErrNoneTests(unittest.TestCase):
    # [L0] An `Err(_) => None` arm in a fn returning Option<..> is the typed absence signal
    def test_err_none_in_option_fn_is_not_flagged(self) -> None:
        source = (
            "fn width(text: &str) -> Option<u32> {\n"
            "    match text.parse::<u32>() {\n"
            "        Ok(width) => Some(width),\n"
            "        Err(_) => None,\n"
            "    }\n}\n"
        )
        self.assertEqual(_lines(source, RUST_PATH, "default-fallback"), [])

    # [L0] The qualified return type `std::option::Option<..>` is an Option too
    def test_err_none_in_qualified_option_fn_is_not_flagged(self) -> None:
        source = (
            "fn width(text: &str) -> std::option::Option<u32> {\n"
            "    match text.parse::<u32>() {\n"
            "        Ok(width) => Some(width),\n"
            "        Err(_) => None,\n"
            "    }\n}\n"
        )
        self.assertEqual(_lines(source, RUST_PATH, "default-fallback"), [])

    # [L0] An `Err(_) => None` arm in a fn returning Result<..> still hides the error: flagged
    def test_err_none_in_result_fn_is_flagged(self) -> None:
        source = (
            "fn width(text: &str) -> Result<u32, String> {\n"
            "    let value = match text.parse::<u32>() {\n"
            "        Ok(width) => Some(width),\n"
            "        Err(_) => None,\n"
            "    };\n"
            "    value.ok_or(String::new())\n}\n"
        )
        self.assertEqual(_lines(source, RUST_PATH, "default-fallback"), [4])

    # [L0] A None arm in a fn returning a plain map (the environment fallback) is still flagged
    def test_err_none_in_plain_return_fn_is_flagged(self) -> None:
        source = (
            "async fn environment(spawn: Spawn) -> HashMap<String, String> {\n"
            "    let found = match spawn.run().await {\n"
            "        Ok(task) => task,\n"
            "        Err(_) => None,\n"
            "    };\n"
            "    found.unwrap_or_default()\n}\n"
        )
        self.assertEqual(_lines(source, RUST_PATH, "default-fallback"), [4])


if __name__ == "__main__":
    unittest.main()
