"""LLM-02 default-fallback (Result vs Option) and empty-catch sleep-guard exemptions.

Each exemption has an exempt case and a still-flagged case. Cases run through the real LLM-02 block
rules on parsed sources, so the tree-sitter shapes the predicates depend on are exercised too.
"""

# ruff: noqa: E501
from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.roles.fallbacks import SLEEP_GUARDS
from topdown.core.rules import llm02_errors
from topdown.core.rules.registry import evaluate_parsed_file


def _config() -> TopdownConfig:
    cfg, err = load_config_from_toml(None, "/repo")
    assert err is None
    return cfg


def _run(source: str, path: str) -> tuple[Violation, ...]:
    parsed = build_parsed_file(source, path, f"/abs/{path}")
    fatal = [msg for msg in parsed.parse_errors if "syntax error" not in msg]
    assert not fatal, fatal
    return evaluate_parsed_file(parsed, _config(), block_rules=llm02_errors.BLOCK_RULES)


def _lines(source: str, path: str, category: str) -> list[int]:
    return [v.line for v in _run(source, path) if v.rule == "LLM-02" and v.category == category]


class RustResultFallbackTests(unittest.TestCase):
    def test_option_receivers_are_never_flagged(self) -> None:
        source = (
            "pub fn run(opt: Option<i64>, map: &std::collections::HashMap<i32, i64>, cursor: &Settings) -> i64 {\n"
            "    let a = opt.unwrap_or_default();\n"
            "    let b = map.get(&1).unwrap_or_default();\n"
            "    let c = cursor.shape.unwrap_or(0);\n"
            "    let d = opt.unwrap_or(0);\n"
            "    a + b + c + d\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lib.rs", "default-fallback"), [])

    def test_result_receivers_are_flagged(self) -> None:
        source = (
            "use std::str::FromStr;\n"
            "fn load(text: &str) -> Result<i64, String> {\n"
            "    text.parse::<i64>().map_err(|e| e.to_string())\n"
            "}\n"
            "pub fn run(text: &str) -> i64 {\n"
            "    let a = text.parse::<i64>().unwrap_or_default();\n"
            "    let b = text.parse::<i64>().unwrap_or(0);\n"
            "    let c = text.parse::<i64>().ok().unwrap_or_default();\n"
            "    let d = load(text).unwrap_or(0);\n"
            '    let e = std::env::var("LIMIT").unwrap_or_default();\n'
            "    let f = i64::from_str(text).unwrap_or_default();\n"
            "    a + b + c + d + e + f\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lib.rs", "default-fallback"), [6, 7, 8, 9, 10, 11])

    def test_in_file_method_returning_result_is_flagged(self) -> None:
        source = (
            "struct Store;\n"
            "impl Store {\n"
            "    fn read(&self) -> Result<i64, String> {\n"
            "        Ok(1)\n"
            "    }\n"
            "    pub fn total(&self) -> i64 {\n"
            "        self.read().unwrap_or_default()\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/store.rs", "default-fallback"), [7])

    def test_option_returning_and_ambiguous_names_are_not_flagged(self) -> None:
        option_fn = (
            "fn find(key: &str) -> Option<i64> {\n"
            "    None\n"
            "}\n"
            "pub fn run(key: &str) -> i64 {\n"
            "    find(key).unwrap_or_default()\n"
            "}\n"
        )
        ambiguous = (
            "struct Disk;\n"
            "struct Cache;\n"
            "impl Disk {\n"
            "    fn load(&self) -> Result<i64, String> {\n"
            "        Ok(1)\n"
            "    }\n"
            "}\n"
            "impl Cache {\n"
            "    fn load(&self) -> Option<i64> {\n"
            "        None\n"
            "    }\n"
            "}\n"
            "pub fn run(disk: &Disk, cache: &Cache) -> i64 {\n"
            "    disk.load().unwrap_or(0) + cache.load().unwrap_or_default()\n"
            "}\n"
        )
        self.assertEqual(_lines(option_fn, "src/a.rs", "default-fallback"), [])
        self.assertEqual(_lines(ambiguous, "src/b.rs", "default-fallback"), [])

    def test_test_items_and_test_paths_skip_result_fallbacks(self) -> None:
        in_test_module = (
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    #[test]\n"
            "    fn parses() {\n"
            '        let value = "1".parse::<i64>().unwrap_or_default();\n'
            "        assert_eq!(value, 1);\n"
            "    }\n"
            "}\n"
        )
        result_in_lib = 'pub fn run() -> i64 {\n    "1".parse::<i64>().unwrap_or_default()\n}\n'
        self.assertEqual(_lines(in_test_module, "src/lib.rs", "default-fallback"), [])
        self.assertEqual(_lines(result_in_lib, "tests/parse_test.rs", "default-fallback"), [])
        self.assertEqual(_lines(result_in_lib, "src/lib.rs", "default-fallback"), [2])

    def test_adapter_await_and_let_bound_results_are_flagged(self) -> None:
        source = (
            "use std::fs;\n"
            "pub async fn run(p: &str) -> usize {\n"
            "    let a = fs::read(p).map_err(|e| e.to_string()).unwrap_or_default();\n"
            "    let b = tokio::fs::File::open(p).await.map(|f| 1).unwrap_or_default();\n"
            "    let r = File::open(p);\n"
            "    let c = r.unwrap_or_else(|_| 0);\n"
            '    let w = fs::write(p, b"x");\n'
            "    let d = w.and_then(|n| Ok(n)).unwrap_or(0);\n"
            "    a.len() + b + c + d\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/fetch.rs", "default-fallback"), [3, 4, 6, 8])

    def test_option_through_adapters_and_let_bindings_stays_unflagged(self) -> None:
        source = (
            "use std::collections::HashMap;\n"
            "fn lookup(key: &str) -> Option<i64> {\n"
            "    None\n"
            "}\n"
            "pub fn run(key: &str, table: &HashMap<String, i64>) -> i64 {\n"
            "    let found = lookup(key);\n"
            "    let a = found.unwrap_or(0);\n"
            "    let b = table.get(key).map(|v| *v).unwrap_or_default();\n"
            "    let c = lookup(key).map(|v| v + 1).unwrap_or_else(|| 0);\n"
            "    a + b + c\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lookup.rs", "default-fallback"), [])

    def test_in_file_option_method_vetoes_the_result_name_list(self) -> None:
        source = (
            "struct Config;\n"
            "impl Config {\n"
            "    fn parse(&self) -> Option<i32> {\n"
            "        None\n"
            "    }\n"
            "}\n"
            "pub fn run(config: &Config) -> i32 {\n"
            "    config.parse().unwrap_or_default() + config.parse().unwrap_or(0)\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/config.rs", "default-fallback"), [])

    def test_in_file_result_method_does_not_veto_std_parse(self) -> None:
        source = (
            "struct Config;\n"
            "impl Config {\n"
            "    fn parse(&self) -> Result<i32, String> {\n"
            "        Ok(1)\n"
            "    }\n"
            "}\n"
            "pub fn run(config: &Config, text: &str) -> i64 {\n"
            "    let a = config.parse().unwrap_or_default();\n"
            "    let b = text.parse::<i64>().unwrap_or(0);\n"
            "    a as i64 + b\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/config.rs", "default-fallback"), [8, 9])

    def test_unwrap_or_else_is_covered_like_unwrap_or(self) -> None:
        source = (
            "pub fn run(text: &str, opt: Option<i64>) -> i64 {\n"
            "    let a = text.parse::<i64>().unwrap_or_else(|_| 0);\n"
            "    let b = opt.unwrap_or_else(|| 0);\n"
            "    a + b\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/else.rs", "default-fallback"), [2])

    def test_saturating_conversion_to_a_const_bound_is_exempt(self) -> None:
        source = (
            "pub fn clamp(n: usize, text: &str) -> u64 {\n"
            "    let a = u64::try_from(n).unwrap_or(u64::MAX);\n"
            "    let b: u8 = n.try_into().unwrap_or(LIMIT);\n"
            "    let c = u64::try_from(n).unwrap_or(0);\n"
            "    let d = text.parse::<u64>().unwrap_or(u64::MAX);\n"
            "    a + u64::from(b) + c + d\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/clamp.rs", "default-fallback"), [4, 5])


class SwiftTryOptionalTests(unittest.TestCase):
    def test_discarded_and_defaulted_try_optional_are_flagged(self) -> None:
        source = (
            "func save(url: URL) {\n"
            "    try? remove(url)\n"
            "    _ = try? remove(url)\n"
            "    let _ = try? remove(url)\n"
            "    let size = try? measure() ?? 0\n"
            "    let total = (try? measure()) ?? 0\n"
            "}\n"
        )
        self.assertEqual(
            _lines(source, "Sources/App/Save.swift", "default-fallback"), [2, 3, 4, 5, 6]
        )

    def test_bound_or_assigned_or_returned_try_optional_is_left_to_the_caller(self) -> None:
        source = (
            "func load(url: URL) -> Int? {\n"
            "    if let kept = try? measure() { use(kept) }\n"
            "    let kept2 = try? measure()\n"
            "    var assigned: Int? = nil\n"
            "    assigned = try? measure()\n"
            "    return try? measure()\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Load.swift", "default-fallback"), [])

    def test_cleanup_scope_and_test_paths_skip_try_optional(self) -> None:
        cleanup = "func close() {\n    _ = try? file.close()\n}\n"
        ordinary = "func save() {\n    _ = try? file.close()\n}\n"
        test_file = "func save() {\n    _ = try? file.close()\n}\n"
        self.assertEqual(_lines(cleanup, "Sources/App/Close.swift", "default-fallback"), [])
        self.assertEqual(_lines(ordinary, "Sources/App/Close.swift", "default-fallback"), [2])
        self.assertEqual(
            _lines(test_file, "Tests/AppTests/SaveTests.swift", "default-fallback"), []
        )

    def test_implicit_return_try_optional_is_not_discarded(self) -> None:
        source = (
            "func first() -> Int? {\n"
            "    try? g()\n"
            "}\n"
            "var cached: Int? {\n"
            "    try? g()\n"
            "}\n"
            "struct Store {\n"
            "    var total: Int? {\n"
            "        get { try? g() }\n"
            "    }\n"
            "}\n"
            "func collect() -> [Int] {\n"
            "    [1].compactMap { try? g() }\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Tail.swift", "default-fallback"), [])

    def test_void_function_and_non_tail_try_optional_are_still_discarded(self) -> None:
        source = (
            "func save(url: URL) {\n"
            "    try? remove(url)\n"
            "}\n"
            "func tidy(url: URL) {\n"
            "    log()\n"
            "    try? remove(url)\n"
            "}\n"
            "func store(url: URL) -> Int? {\n"
            "    return try? remove(url)\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Tail.swift", "default-fallback"), [2, 6])

    def test_foreach_and_each_closures_discard_their_try_optional(self) -> None:
        source = (
            "func purge(urls: [URL]) {\n"
            "    urls.forEach { try? remove($0) }\n"
            "    urls.each({ try? remove($0) })\n"
            "    let sizes = urls.compactMap { try? size($0) }\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Purge.swift", "default-fallback"), [2, 3])

    def test_try_optional_task_sleep_is_exempt_but_other_discards_are_flagged(self) -> None:
        source = (
            "func tick(url: URL) {\n"
            "    Task {\n"
            "        try? await Task.sleep(nanoseconds: 2)\n"
            "        guard !Task.isCancelled else { return }\n"
            "    }\n"
            "    try? remove(url)\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Tick.swift", "default-fallback"), [6])


class SleepGuardTests(unittest.TestCase):
    def test_swift_awaited_task_sleep_guard_is_exempt_but_other_awaits_are_flagged(self) -> None:
        source = (
            "func tick() async {\n"
            "    do {\n"
            "        try await Task.sleep(nanoseconds: 1)\n"
            "    } catch {\n"
            "    }\n"
            "    do {\n"
            "        try await work()\n"
            "    } catch {\n"
            "    }\n"
            "    do {\n"
            "        try Task.sleep(nanoseconds: 1)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/Tick.swift", "empty-catch"), [8, 12])

    def test_typescript_awaited_sleep_guard_is_exempt_but_unawaited_sleep_is_flagged(self) -> None:
        source = (
            "async function tick() {\n"
            "  try {\n"
            "    await sleep(100);\n"
            "  } catch {}\n"
            "  try {\n"
            "    await new Promise((r) => setTimeout(r, 100));\n"
            "  } catch {}\n"
            "  try {\n"
            "    await fetchThing();\n"
            "  } catch {}\n"
            "  try {\n"
            "    sleep(100);\n"
            "  } catch {}\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/tick.ts", "empty-catch"), [10, 13])

    def test_python_sleep_guard_needs_an_explicit_cancellation_clause(self) -> None:
        source = (
            "import asyncio\n"
            "\n"
            "async def tick() -> None:\n"
            "    try:\n"
            "        await asyncio.sleep(1)\n"
            "    except asyncio.CancelledError:\n"
            "        raise\n"
            "    except Exception:\n"
            "        pass\n"
            "\n"
            "async def tock() -> None:\n"
            "    try:\n"
            "        await asyncio.sleep(1)\n"
            "    except Exception:\n"
            "        pass\n"
            "\n"
            "async def tuck() -> None:\n"
            "    try:\n"
            "        await asyncio.sleep(1)\n"
            "    except BaseException:\n"
            "        pass\n"
            "\n"
            "async def tack() -> None:\n"
            "    try:\n"
            "        await work()\n"
            "    except asyncio.CancelledError:\n"
            "        raise\n"
            "    except Exception:\n"
            "        pass\n"
        )
        self.assertEqual(_lines(source, "src/p.py", "empty-catch"), [14, 20, 28])

    def test_python_tuple_cancellation_clause_also_counts(self) -> None:
        source = (
            "import asyncio\n"
            "\n"
            "async def tick() -> None:\n"
            "    try:\n"
            "        await asyncio.sleep(1)\n"
            "    except (asyncio.CancelledError, KeyboardInterrupt):\n"
            "        raise\n"
            "    except Exception:\n"
            "        pass\n"
        )
        self.assertEqual(_lines(source, "src/p.py", "empty-catch"), [])

    def test_rust_sleep_mapping_is_data_only_because_rust_has_no_catch_handler(self) -> None:
        source = (
            "pub async fn tick() {\n"
            "    let _ = tokio::time::sleep(std::time::Duration::from_millis(1)).await;\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lib.rs", "empty-catch"), [])
        self.assertIn("tokio.time.sleep", SLEEP_GUARDS["rust"].sleep_calls)
        self.assertEqual(SLEEP_GUARDS["rust"].body_nodes, frozenset())

    def test_sleep_only_guard_with_trivial_loop_control_is_exempt(self) -> None:
        typescript = (
            "async function poll() {\n"
            "  for (;;) {\n"
            "    try {\n"
            "      await sleep(100);\n"
            "      continue;\n"
            "    } catch {}\n"
            "  }\n"
            "}\n"
        )
        python = (
            "import asyncio\n"
            "\n"
            "async def poll() -> None:\n"
            "    while True:\n"
            "        try:\n"
            "            await asyncio.sleep(1)\n"
            "            continue\n"
            "        except asyncio.CancelledError:\n"
            "            raise\n"
            "        except Exception:\n"
            "            pass\n"
        )
        swift = (
            "func poll() async {\n"
            "    while true {\n"
            "        do {\n"
            "            try await Task.sleep(nanoseconds: 1)\n"
            "            continue\n"
            "        } catch {\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(typescript, "src/poll.ts", "empty-catch"), [])
        self.assertEqual(_lines(python, "src/poll.py", "empty-catch"), [])
        self.assertEqual(_lines(swift, "Sources/App/Poll.swift", "empty-catch"), [])

    def test_sleep_guard_with_other_work_or_nested_sleep_is_flagged(self) -> None:
        typescript = (
            "async function tick() {\n"
            "  try {\n"
            "    await fetchIt();\n"
            "    await sleep(10);\n"
            "  } catch (e) {}\n"
            "  try {\n"
            "    await Promise.all([doWork(), sleep(10)]);\n"
            "  } catch (e) {}\n"
            "  try {\n"
            "    await doWork(sleep(1));\n"
            "  } catch (e) {}\n"
            "  try {\n"
            "    await sleep(10);\n"
            "    return work();\n"
            "  } catch {}\n"
            "}\n"
        )
        python = (
            "import asyncio\n"
            "\n"
            "async def tick() -> None:\n"
            "    try:\n"
            "        await work()\n"
            "        await asyncio.sleep(1)\n"
            "    except asyncio.CancelledError:\n"
            "        raise\n"
            "    except Exception:\n"
            "        pass\n"
        )
        swift = (
            "func tick() async {\n"
            "    do {\n"
            "        try await work()\n"
            "        try await Task.sleep(nanoseconds: 1)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(typescript, "src/tick.ts", "empty-catch"), [5, 8, 11, 15])
        self.assertEqual(_lines(python, "src/tick.py", "empty-catch"), [9])
        self.assertEqual(_lines(swift, "Sources/App/Tick.swift", "empty-catch"), [5])

    def test_promise_timer_sleep_guard_is_exempt(self) -> None:
        source = (
            "async function tick() {\n"
            "  try {\n"
            "    await new Promise((r) => setTimeout(r, 100));\n"
            "  } catch {}\n"
            "  try {\n"
            "    await new Promise<void>((resolve) => { setTimeout(resolve, 50); });\n"
            "  } catch {}\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/timer.ts", "empty-catch"), [])

    def test_promise_guard_with_other_executor_work_or_other_constructor_is_flagged(self) -> None:
        source = (
            "async function tick() {\n"
            "  try {\n"
            "    await doWork(sleep(1));\n"
            "  } catch {}\n"
            "  try {\n"
            "    await new Promise((r) => { doWork(); setTimeout(r, 100); });\n"
            "  } catch {}\n"
            "  try {\n"
            "    await new Waiter((r) => setTimeout(r, 100));\n"
            "  } catch {}\n"
            "  try {\n"
            "    await new Promise((r) => fetchThing(r));\n"
            "  } catch {}\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/timer.ts", "empty-catch"), [4, 7, 10, 13])


class EmptyCatchIntentTests(unittest.TestCase):
    def test_comment_only_catch_bodies_state_intent_and_are_not_silent(self) -> None:
        typescript = (
            "export function load(): void {\n"
            "  try {\n"
            "    JSON.parse('{');\n"
            "  } catch {\n"
            "    // the cache may be cold; the fallback path handles it\n"
            "  }\n"
            "  try {\n"
            "    JSON.parse('[');\n"
            "  } catch (error) {\n"
            "    /* ignore: optional cache warm-up */\n"
            "  }\n"
            "}\n"
        )
        swift = (
            "func save() {\n"
            "    do {\n"
            "        try work()\n"
            "    } catch {\n"
            "        // ignore: the file is optional\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(typescript, "src/load.ts", "empty-catch"), [])
        self.assertEqual(_lines(swift, "Sources/App/Save.swift", "empty-catch"), [])

    def test_empty_or_blank_comment_catch_bodies_still_flag(self) -> None:
        typescript = (
            "export function load(): void {\n"
            "  try {\n"
            "    JSON.parse('{');\n"
            "  } catch {}\n"
            "  try {\n"
            "    JSON.parse('[');\n"
            "  } catch (error) {\n"
            "  }\n"
            "  try {\n"
            "    JSON.parse('(');\n"
            "  } catch {\n"
            "    /**/\n"
            "  }\n"
            "}\n"
        )
        swift = "func save() {\n    do {\n        try work()\n    } catch {\n    }\n}\n"
        self.assertEqual(_lines(typescript, "src/load.ts", "empty-catch"), [4, 7, 11])
        self.assertEqual(_lines(swift, "Sources/App/Save.swift", "empty-catch"), [4])

    def test_r10b_intent_comment_needs_three_words_that_are_not_stoplist_tokens(self) -> None:
        # The vscode-style sentence is intent; `ignore`, `TODO: pass` and `ignore, noop` are not.
        vscode_style = (
            "export function load(): void {\n"
            "  try {\n"
            "    JSON.parse('{');\n"
            "  } catch {\n"
            "    // Do nothing if the file does not exist\n"
            "  }\n"
            "}\n"
        )
        python_no_op = (
            "def load() -> None:\n"
            "    try:\n"
            "        read()\n"
            "    except Exception:\n"
            "        # no-op when the cache file is absent\n"
            "        pass\n"
        )
        self.assertEqual(_lines(vscode_style, "src/load.ts", "empty-catch"), [])
        self.assertEqual(_lines(python_no_op, "src/load.py", "empty-catch"), [])

    def test_r10b_single_or_stoplist_only_comments_leave_the_handler_silent(self) -> None:
        typescript = (
            "export function load(): void {\n"
            "  try {\n"
            "    JSON.parse('{');\n"
            "  } catch {\n"
            "    // ignore\n"
            "  }\n"
            "  try {\n"
            "    JSON.parse('[');\n"
            "  } catch (error) {\n"
            "    // ignore: pass, noop\n"
            "  }\n"
            "}\n"
        )
        python = (
            "def load() -> None:\n"
            "    try:\n"
            "        read()\n"
            "    except Exception:\n"
            "        # TODO: pass\n"
            "        pass\n"
        )
        swift = "func save() {\n    do {\n        try work()\n    } catch {\n        // ignore\n    }\n}\n"
        self.assertEqual(_lines(typescript, "src/load.ts", "empty-catch"), [4, 9])
        self.assertEqual(_lines(python, "src/load.py", "empty-catch"), [4])
        self.assertEqual(_lines(swift, "Sources/App/Save.swift", "empty-catch"), [4])

    def test_test_file_catch_guarding_an_explicit_fail_is_exempt(self) -> None:
        source = (
            "test('rejects', async () => {\n"
            "  try {\n"
            "    await run();\n"
            "    assert.fail('should not be here');\n"
            "  } catch (err) {}\n"
            "});\n"
        )
        self.assertEqual(_lines(source, "src/run.test.ts", "empty-catch"), [])

    def test_fail_guard_outside_test_files_and_fail_free_test_catches_still_flag(self) -> None:
        guarded_source = (
            "test('rejects', async () => {\n"
            "  try {\n"
            "    await run();\n"
            "    assert.fail('should not be here');\n"
            "  } catch (err) {}\n"
            "});\n"
        )
        fail_free_test = (
            "test('rejects', async () => {\n  try {\n    await run();\n  } catch (err) {}\n});\n"
        )
        self.assertEqual(_lines(guarded_source, "src/run.ts", "empty-catch"), [5])
        self.assertEqual(_lines(fail_free_test, "src/run.test.ts", "empty-catch"), [4])

    def test_python_pass_or_ellipsis_with_a_comment_is_not_silent(self) -> None:
        leading = (
            "def load() -> None:\n"
            "    try:\n"
            "        read()\n"
            "    except Exception:\n"
            "        # the cache may be cold\n"
            "        pass\n"
        )
        trailing = (
            "def load() -> None:\n"
            "    try:\n"
            "        read()\n"
            "    except Exception:\n"
            "        pass  # the cache may be cold\n"
        )
        ellipsis = (
            "def load() -> None:\n"
            "    try:\n"
            "        read()\n"
            "    except Exception:\n"
            "        ...  # the cache may be cold\n"
        )
        self.assertEqual(_lines(leading, "src/load.py", "empty-catch"), [])
        self.assertEqual(_lines(trailing, "src/load.py", "empty-catch"), [])
        self.assertEqual(_lines(ellipsis, "src/load.py", "empty-catch"), [])

    def test_bare_python_pass_without_a_comment_still_flags(self) -> None:
        source = (
            "def load() -> None:\n    try:\n        read()\n    except Exception:\n        pass\n"
        )
        self.assertEqual(_lines(source, "src/load.py", "empty-catch"), [4])


class IntentCommentCatchTests(unittest.TestCase):
    def test_trailing_or_leading_comment_on_a_returning_catch_states_intent(self) -> None:
        trailing = (
            "export async function load(dir: string): Promise<Config | undefined> {\n"
            "  try {\n"
            "    return JSON.parse(await readFile(dir));\n"
            "  } catch (err) {\n"
            "    return undefined; // Do nothing. No language pack config.\n"
            "  }\n"
            "}\n"
        )
        leading = (
            "export function load(): number | undefined {\n"
            "  try {\n"
            "    return read();\n"
            "  } catch (err) {\n"
            "    // the cache may be cold\n"
            "    return undefined;\n"
            "  }\n"
            "}\n"
        )
        plain = (
            "export function load(): number | undefined {\n"
            "  try {\n"
            "    return read();\n"
            "  } catch (err) {\n"
            "    return undefined;\n"
            "  }\n"
            "}\n"
        )
        self.assertEqual(_lines(trailing, "src/nls.ts", "empty-catch"), [])
        self.assertEqual(_lines(leading, "src/load.ts", "empty-catch"), [])
        # H5: a catch-all that only returns `undefined` is a typed default (warn), not an empty swallow
        self.assertEqual(_lines(plain, "src/load.ts", "empty-catch"), [])
        self.assertEqual(_lines(plain, "src/load.ts", "default-fallback"), [4])

    def test_swift_trailing_comment_on_a_bare_return_catch_states_intent(self) -> None:
        commented = (
            "func save() {\n"
            "    do {\n"
            "        try work()\n"
            "    } catch {\n"
            "        return // best effort: the file is optional\n"
            "    }\n"
            "}\n"
        )
        plain = (
            "func save() {\n    do {\n        try work()\n    } catch {\n        return\n    }\n}\n"
        )
        self.assertEqual(_lines(commented, "Sources/App/Save.swift", "empty-catch"), [])
        self.assertEqual(_lines(plain, "Sources/App/Save.swift", "empty-catch"), [4])


class ExpectedThrowGuardTests(unittest.TestCase):
    def test_test_file_catch_after_a_throw_ending_the_try_is_exempt(self) -> None:
        source = (
            "test('returns early', async function () {\n"
            "  try {\n"
            "    for await (const item of iter) {\n"
            "      assert.strictEqual(item, 1);\n"
            "      throw new Error();\n"
            "    }\n"
            "  } catch (e) {\n"
            "\n"
            "  }\n"
            "  assert.strictEqual(calledOnReturn, true);\n"
            "});\n"
        )
        self.assertEqual(_lines(source, "src/base/test/common/async.test.ts", "empty-catch"), [])

    def test_throw_guards_outside_test_files_or_not_ending_the_try_still_flag(self) -> None:
        loop_without_throw = (
            "test('returns early', async function () {\n"
            "  try {\n"
            "    for await (const item of iter) {\n"
            "      assert.strictEqual(item, 1);\n"
            "    }\n"
            "  } catch (e) {}\n"
            "});\n"
        )
        throw_not_last = (
            "test('rejects', async function () {\n"
            "  try {\n"
            "    throw new Error();\n"
            "    await run();\n"
            "  } catch (e) {}\n"
            "});\n"
        )
        guarded_in_library = (
            "export async function run(): Promise<void> {\n"
            "  try {\n"
            "    throw new Error();\n"
            "  } catch (e) {}\n"
            "}\n"
        )
        self.assertEqual(_lines(loop_without_throw, "src/run.test.ts", "empty-catch"), [6])
        self.assertEqual(_lines(throw_not_last, "src/run.test.ts", "empty-catch"), [5])
        self.assertEqual(_lines(guarded_in_library, "src/run.ts", "empty-catch"), [4])

    def test_python_test_file_raise_guard_is_exempt(self) -> None:
        guarded = (
            "def test_rejects() -> None:\n"
            "    try:\n"
            "        run()\n"
            '        raise AssertionError("should not get here")\n'
            "    except Exception:\n"
            "        pass\n"
        )
        fail_free = "def test_rejects() -> None:\n    try:\n        run()\n    except Exception:\n        pass\n"
        self.assertEqual(_lines(guarded, "tests/test_run.py", "empty-catch"), [])
        self.assertEqual(_lines(fail_free, "tests/test_run.py", "empty-catch"), [4])
        self.assertEqual(_lines(guarded, "src/run.py", "empty-catch"), [5])

    def test_swift_test_file_throw_guard_is_exempt_outside_tests_it_flags(self) -> None:
        guarded = (
            "func testRejects() throws {\n"
            "    do {\n"
            "        try run()\n"
            "        throw TestFailure()\n"
            "    } catch {}\n"
            "}\n"
        )
        self.assertEqual(_lines(guarded, "tests/run_test.swift", "empty-catch"), [])
        self.assertEqual(_lines(guarded, "Sources/App/Run.swift", "empty-catch"), [5])


class CatchAllScopeTests(unittest.TestCase):
    def test_truly_empty_catch_all_around_real_work_still_blocks_in_each_language(self) -> None:
        typescript = (
            "export async function save(path: string): Promise<void> {\n"
            "  try {\n"
            "    await write(path);\n"
            "    await commit(path);\n"
            "  } catch {}\n"
            "}\n"
        )
        swift = (
            "func save(path: String) throws {\n"
            "    do {\n"
            "        try write(path)\n"
            "        try commit(path)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        python = (
            "def save(path: str) -> None:\n"
            "    try:\n"
            "        write(path)\n"
            "        commit(path)\n"
            "    except Exception:\n"
            "        pass\n"
        )
        self.assertEqual(_lines(typescript, "src/save.ts", "empty-catch"), [5])
        self.assertEqual(_lines(swift, "Sources/App/Save.swift", "empty-catch"), [5])
        self.assertEqual(_lines(python, "src/save.py", "empty-catch"), [5])

    def test_specific_error_type_catches_are_exempt_and_catch_alls_still_flag(self) -> None:
        source = (
            "func tick() async {\n"
            "    do {\n"
            "        try await op()\n"
            "    } catch is CancellationError {\n"
            "        return\n"
            "    } catch let error as URLError {\n"
            "    } catch let error {\n"
            "    } catch let error as Error {\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Tick.swift", "empty-catch"), [7, 8, 9])

    def test_specific_python_except_is_exempt_even_when_it_returns_a_default(self) -> None:
        source = (
            "def load() -> object:\n"
            "    try:\n"
            "        return read()\n"
            "    except ValueError:\n"
            "        return None\n"
        )
        self.assertEqual(_lines(source, "src/load.py", "empty-catch"), [])
        self.assertEqual(_lines(source, "src/load.py", "default-fallback"), [])


class TypedSentinelTests(unittest.TestCase):
    def test_catch_all_returning_a_typed_default_is_a_default_fallback_warning(self) -> None:
        typescript = (
            "export function load(path: string): unknown {\n"
            "  try {\n"
            "    return read(path);\n"
            "  } catch {\n"
            "    return {value};\n"
            "  }\n"
            "}\n"
        )
        for value in ("null", "undefined", "false", "[]", "{}"):
            with self.subTest(value=value):
                source = typescript.replace("{value}", value)
                self.assertEqual(_lines(source, "src/load.ts", "empty-catch"), [])
                self.assertEqual(_lines(source, "src/load.ts", "default-fallback"), [4])
        swift = (
            "func load(path: String) -> Int? {\n"
            "    do {\n"
            "        return try read(path)\n"
            "    } catch {\n"
            "        return nil\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(swift, "Sources/App/Load.swift", "empty-catch"), [])
        self.assertEqual(_lines(swift, "Sources/App/Load.swift", "default-fallback"), [4])
        python = (
            "def load() -> object:\n"
            "    try:\n"
            "        return read()\n"
            "    except:\n"
            "        return False\n"
        )
        self.assertEqual(_lines(python, "src/load.py", "empty-catch"), [])
        self.assertEqual(_lines(python, "src/load.py", "default-fallback"), [4])

    def test_quiet_empty_returns_and_bare_returns_stay_empty_catch(self) -> None:
        empty_string = (
            "export function load(path: string): string {\n"
            "  try {\n"
            "    return read(path);\n"
            "  } catch {\n"
            "    return '';\n"
            "  }\n"
            "}\n"
        )
        bare = (
            "export function save(path: string): void {\n"
            "  try {\n"
            "    write(path);\n"
            "  } catch {\n"
            "    return;\n"
            "  }\n"
            "}\n"
        )
        for source in (empty_string, bare):
            with self.subTest(source=source):
                self.assertEqual(_lines(source, "src/io.ts", "empty-catch"), [4])
                self.assertEqual(_lines(source, "src/io.ts", "default-fallback"), [])


class CleanupCallTryTests(unittest.TestCase):
    def test_single_cleanup_call_with_an_empty_catch_warns_not_blocks(self) -> None:
        typescript = (
            "export async function clear(dir: string, file: string): Promise<void> {\n"
            "  try {\n"
            "    await fs.promises.rm(dir, { recursive: true });\n"
            "  } catch {}\n"
            "  try {\n"
            "    fs.rmSync(file);\n"
            "  } catch {}\n"
            "}\n"
        )
        swift = (
            "func clear(url: URL) {\n"
            "    do {\n"
            "        try FileManager.default.removeItem(at: url)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        python = (
            "def tidy(conn: object, path: str) -> None:\n"
            "    try:\n"
            "        conn.close()\n"
            "    except Exception:\n"
            "        pass\n"
            "    try:\n"
            "        os.unlink(path)\n"
            "    except Exception:\n"
            "        pass\n"
        )
        self.assertEqual(_lines(typescript, "src/clear.ts", "empty-catch"), [])
        self.assertEqual(_lines(swift, "Sources/App/Clear.swift", "empty-catch"), [])
        self.assertEqual(_lines(python, "src/tidy.py", "empty-catch"), [])
        self.assertEqual(_lines(typescript, "src/clear.ts", "discarded-error"), [4, 7])
        self.assertEqual(_lines(swift, "Sources/App/Clear.swift", "discarded-error"), [4])
        self.assertEqual(_lines(python, "src/tidy.py", "discarded-error"), [4, 8])

    def test_cleanup_discard_level_is_warn(self) -> None:
        swift = (
            "func clear(url: URL) {\n"
            "    do {\n"
            "        try FileManager.default.removeItem(at: url)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        found = [
            v for v in _run(swift, "Sources/App/Clear.swift") if v.category == "discarded-error"
        ]
        self.assertTrue(found)
        self.assertTrue(all(v.level == "warn" for v in found))

    def test_cleanup_scope_function_stays_silent(self) -> None:
        swift = (
            "func tearDown(url: URL) {\n"
            "    do {\n"
            "        try FileManager.default.removeItem(at: url)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(swift, "Sources/App/Clear.swift", "discarded-error"), [])

    def test_audit_remove_item_repro(self) -> None:
        swift = (
            "import Foundation\n"
            "func run(path: String) {\n"
            "    do {\n"
            "        try FileManager.default.removeItem(atPath: path)\n"
            "    } catch {\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(swift, "Sources/App/E.swift", "discarded-error"), [5])
        self.assertEqual(_lines(swift, "Sources/App/E.swift", "empty-catch"), [])

    def test_cleanup_with_other_work_or_a_non_cleanup_call_is_still_flagged(self) -> None:
        two_statements = (
            "export async function purge(dir: string): Promise<void> {\n"
            "  try {\n"
            "    await rm(dir, { recursive: true });\n"
            "    await commit(dir);\n"
            "  } catch {}\n"
            "}\n"
        )
        not_cleanup = (
            "export function purge(dir: string): void {\n"
            "  try {\n"
            "    write(dir);\n"
            "  } catch {}\n"
            "}\n"
        )
        self.assertEqual(_lines(two_statements, "src/purge.ts", "empty-catch"), [5])
        self.assertEqual(_lines(not_cleanup, "src/purge.ts", "empty-catch"), [4])


class PrecedingIntentCommentTests(unittest.TestCase):
    def test_intent_comment_directly_before_the_catch_keyword_counts(self) -> None:
        typescript = (
            "export function load(path: string): void {\n"
            "  try {\n"
            "    write(path);\n"
            "  }\n"
            "  // the file is optional, so a miss is fine\n"
            "  catch {}\n"
            "}\n"
        )
        swift = (
            "func load(path: String) {\n"
            "    do {\n"
            "        try write(path)\n"
            "    }\n"
            "    // the file is optional, so a miss is fine\n"
            "    catch {}\n"
            "}\n"
        )
        python = (
            "def load(path: str) -> None:\n"
            "    try:\n"
            "        write(path)\n"
            "        # the file is optional, so a miss is fine\n"
            "    except Exception:\n"
            "        pass\n"
        )
        self.assertEqual(_lines(typescript, "src/load.ts", "empty-catch"), [])
        self.assertEqual(_lines(swift, "Sources/App/Load.swift", "empty-catch"), [])
        self.assertEqual(_lines(python, "src/load.py", "empty-catch"), [])

    def test_stoplist_or_distant_comments_do_not_count_before_the_catch(self) -> None:
        stoplist = (
            "export function load(path: string): void {\n"
            "  try {\n"
            "    write(path);\n"
            "  }\n"
            "  // ignore\n"
            "  catch {}\n"
            "}\n"
        )
        distant = (
            "export function load(path: string): void {\n"
            "  // the file is optional, so a miss is fine\n"
            "  try {\n"
            "    write(path);\n"
            "  } catch {}\n"
            "}\n"
        )
        self.assertEqual(_lines(stoplist, "src/load.ts", "empty-catch"), [6])
        self.assertEqual(_lines(distant, "src/load.ts", "empty-catch"), [5])


class RustEnvVarAndDroppedEntityTests(unittest.TestCase):
    def test_env_var_ok_chains_are_exempt_but_other_env_fallbacks_still_flag(self) -> None:
        source = (
            "use std::env;\n"
            "pub fn poll(text: &str) -> u64 {\n"
            '    let a: u64 = std::env::var("ZED_POLL_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(2000);\n'
            '    let b = env::var("ZED_COOLDOWN").ok().unwrap_or_default();\n'
            '    let c = env::var("ZED_LIMIT").unwrap_or_default();\n'
            "    let d = text.parse::<u64>().ok().unwrap_or_default();\n"
            "    a + b + c + d\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lib.rs", "default-fallback"), [5, 6])

    def test_dropped_entity_update_and_read_with_fallbacks_are_exempt(self) -> None:
        source = (
            "pub struct Handle;\n"
            "impl Handle {\n"
            "    pub fn update<R>(&self, f: impl FnOnce(&mut i64) -> R) -> Result<R, String> {\n"
            "        let mut value = 0;\n"
            "        Ok(f(&mut value))\n"
            "    }\n"
            "    pub fn load(&self) -> Result<i64, String> {\n"
            "        Ok(1)\n"
            "    }\n"
            "}\n"
            "pub fn notify(handle: &Handle) -> bool {\n"
            "    handle.update(|value| *value > 0).unwrap_or(false)\n"
            "}\n"
            "pub fn read(handle: &Handle) -> bool {\n"
            "    handle.read_with(|value| *value > 0).unwrap_or(false)\n"
            "}\n"
            "pub fn total(handle: &Handle) -> i64 {\n"
            "    handle.load().unwrap_or_default()\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/handle.rs", "default-fallback"), [18])

    def test_dropped_entity_anywhere_in_the_receiver_chain_is_exempt(self) -> None:
        source = (
            "pub fn notify(handle: &Handle, window: &Window) -> i64 {\n"
            "    let a = handle\n"
            "        .update(cx, |value, cx| *value + 1)\n"
            "        .ok()\n"
            "        .unwrap_or_default();\n"
            "    let b = handle.read_with(cx, |value, _| *value).ok().unwrap_or_default();\n"
            "    let c = window.update_window(id, |_, window, cx| 1).ok().unwrap_or_default();\n"
            "    let d = handle\n"
            "        .update_in(cx, |value, window, cx| *value)\n"
            "        .unwrap_or_else(|_| 0);\n"
            "    let e = handle.update(cx, |value, cx| *value).map_err(|e| e.to_string()).unwrap_or_default();\n"
            "    a + b + c + d + e\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/notify.rs", "default-fallback"), [])

    def test_fallbacks_outside_a_dropped_entity_receiver_still_flag(self) -> None:
        source = (
            "pub fn parse_all(handle: &Handle, text: &str) -> i64 {\n"
            "    let a = text.parse::<i64>().ok().unwrap_or_default();\n"
            "    let b = text.parse::<i64>().unwrap_or(handle.read_with(cx, |v, _| *v).unwrap_or(0));\n"
            "    let c = text.parse::<i64>().ok().map(|v| handle.update(cx, |w, _| *w).unwrap_or(0)).unwrap_or_default();\n"
            "    a + b + c\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/parse.rs", "default-fallback"), [2, 3, 4])


class SwiftDecoderDefaultTests(unittest.TestCase):
    def test_literal_defaults_in_init_from_decoder_are_exempt(self) -> None:
        source = (
            "public struct Settings: Decodable {\n"
            "  public init(from decoder: Decoder) throws {\n"
            "    let container = try decoder.container(keyedBy: CodingKeys.self)\n"
            "    self.enableHaptics = (try? container.decode(Bool.self, forKey: .enableHaptics)) ?? true\n"
            "    self.colorScheme = (try? container.decode(ColorScheme.self, forKey: .colorScheme)) ?? .system\n"
            "    self.musicVolume = (try? container.decode(Float.self, forKey: .musicVolume)) ?? -1\n"
            "    self.soundVolume = (try? container.decode(Float.self, forKey: .soundVolume)) ?? volumeDefault\n"
            "  }\n"
            "  public init(settings: Data) {\n"
            "    self.enableHaptics = (try? decode(Bool.self, from: settings)) ?? true\n"
            "  }\n"
            "  public func reload() {\n"
            "    self.enableHaptics = (try? container.decode(Bool.self, forKey: .enableHaptics)) ?? true\n"
            "  }\n"
            "}\n"
        )
        self.assertEqual(
            _lines(source, "Sources/App/Settings.swift", "default-fallback"), [7, 10, 13]
        )

    def test_discarded_awaited_task_value_is_exempt_but_other_awaited_discards_flag(self) -> None:
        source = (
            "func drain(task: Task<Void, Error>, client: Client) async {\n"
            "    _ = try? await task.value\n"
            "    _ = try? await client.put(endpoint)\n"
            "    try? await task.value\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "Sources/App/Drain.swift", "default-fallback"), [3, 4])


class DiscardedErrorTests(unittest.TestCase):
    def test_rust_discards_are_flagged_and_non_fallible_ones_exempt(self) -> None:
        source = (
            "pub fn run(tx: Sender, text: &str, guard: Guard) {\n"
            "    let _ = tx.send(1);\n"
            "    text.parse::<i64>().ok();\n"
            "    match text.parse::<i64>() {\n"
            "        Err(_) => {}\n"
            "        Ok(_) => {}\n"
            "    }\n"
            "    let _ = guard;\n"
            "    drop(tx);\n"
            "}\n"
        )
        # Line 2 is a channel send whose Err means the receiver is gone (task 0.31 H10): exempt.
        self.assertEqual(_lines(source, "src/lib.rs", "discarded-error"), [3, 5])

    def test_rust_test_paths_and_non_empty_err_arms_are_skipped(self) -> None:
        source = (
            "pub fn run(text: &str) {\n"
            "    match text.parse::<i64>() {\n"
            "        Err(_) => { log(); }\n"
            "        Ok(_) => {}\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lib.rs", "discarded-error"), [])
        flagged = "pub fn run(tx: Sender) {\n    let _ = tx.send(1);\n}\n"
        self.assertEqual(_lines(flagged, "tests/it.rs", "discarded-error"), [])

    def test_go_blank_assignment_needs_error_evidence(self) -> None:
        source = (
            "package main\n\nfunc save() error { return nil }\n\nfunc count() int { return 1 }\n\n"
            "func run() {\n\t_ = save()\n\t_ = count()\n\t_, _ = os.Open(p)\n\t_ = os.Remove(p)\n}\n"
        )
        self.assertEqual(_lines(source, "main.go", "discarded-error"), [8, 11])

    def test_zig_empty_catch_is_flagged_and_handled_catch_exempt(self) -> None:
        source = (
            "fn run() void {\n"
            "    work() catch {};\n"
            "    work() catch |_| {};\n"
            "    work() catch |err| handle(err);\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/main.zig", "discarded-error"), [2, 3])


class DroppedEntityClosureTests(unittest.TestCase):
    def test_update_without_a_closure_argument_is_not_exempt(self) -> None:
        source = (
            "struct Db;\n"
            "impl Db {\n"
            "    pub fn update(&self, row: i64) -> Result<usize, String> { Ok(1) }\n"
            "}\n"
            "pub fn store(db: &Db, handle: &Handle, cx: &mut Cx) -> usize {\n"
            "    let a = db.update(1).unwrap_or_default();\n"
            "    let b = handle.update(cx, |value, _| *value).unwrap_or_default();\n"
            "    a + b\n"
            "}\n"
        )
        self.assertEqual(_lines(source, "src/lib.rs", "default-fallback"), [6])


class SwiftSilentCatchTests(unittest.TestCase):
    PATH = "Sources/App/E.swift"

    def _swift(self, catch: str, body: str) -> str:
        return (
            "func work() throws {}\n"
            "func run() {\n    do {\n        try work()\n"
            f"    }} {catch} {{\n{body}    }}\n}}\n"
        )

    def test_three_word_comment_is_empty(self) -> None:
        src = self._swift("catch", "        // ignore this error\n")
        self.assertEqual(_lines(src, self.PATH, "empty-catch"), [5])

    def test_four_word_intent_comment_is_exempt(self) -> None:
        src = self._swift("catch", "        // cache miss is fine\n")
        self.assertEqual(_lines(src, self.PATH, "empty-catch"), [])

    def test_discarding_the_error_is_empty(self) -> None:
        src = self._swift("catch", "        _ = error\n")
        self.assertEqual(_lines(src, self.PATH, "empty-catch"), [5])

    def test_nserror_binding_catches_everything(self) -> None:
        src = self._swift("catch let failure as NSError", "")
        self.assertEqual(_lines(src, self.PATH, "empty-catch"), [5])

    def test_specific_error_type_still_exempt(self) -> None:
        src = self._swift("catch let failure as DecodingError", "")
        self.assertEqual(_lines(src, self.PATH, "empty-catch"), [])

    def test_python_discard_is_empty(self) -> None:
        src = (
            "def load(path):\n    try:\n        return read(path)\n"
            "    except Exception as exc:\n        _ = exc\n"
        )
        self.assertEqual(_lines(src, "src/load.py", "empty-catch"), [4])

    def test_python_three_word_comment_is_empty(self) -> None:
        src = (
            "def load(path):\n    try:\n        return read(path)\n"
            "    except Exception:\n        pass  # ignore this error\n"
        )
        self.assertEqual(_lines(src, "src/load.py", "empty-catch"), [4])


if __name__ == "__main__":
    unittest.main()
