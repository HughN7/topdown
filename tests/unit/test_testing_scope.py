"""Pins configurable per-path and per-item test detection (Task 0.6)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import FunctionEntry, ParsedBlock, Violation
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.core.testing_scope import glob_match, is_test_item, is_test_path


def _has(found: list[Violation], rule: str, category: str) -> bool:
    return any(v.rule == rule and v.category == category for v in found)


class TestingScopeTests(unittest.TestCase):
    def _cfg(self, toml_text: str = "") -> TopdownConfig:
        cfg, err = load_config_from_toml(toml_text, "")
        self.assertIsNone(err)
        return cfg

    def _check(self, source: str, rel_path: str, toml_text: str = "") -> list[Violation]:
        parsed = build_parsed_file(source, rel_path, "")
        return list(evaluate_parsed_file(parsed, self._cfg(toml_text)))

    def _block_and_entry(
        self, source: str, rel_path: str, name: str
    ) -> tuple[ParsedBlock, FunctionEntry]:
        block = build_parsed_file(source, rel_path, "").blocks[0]
        entries = (*block.top_functions, *block.member_functions)
        return block, next(entry for entry in entries if entry.name == name)

    def test_rust_tests_suffix(self) -> None:
        self.assertTrue(is_test_path("crates/editor/src/editor_tests.rs", self._cfg()))

    def test_benches_dir(self) -> None:
        self.assertTrue(is_test_path("benches/perf.rs", self._cfg()))
        self.assertFalse(is_test_path("src/perf.rs", self._cfg()))

    def test_swift_tests_dir(self) -> None:
        self.assertTrue(is_test_path("App/Tests/FooTests.swift", self._cfg()))

    def test_swift_production_test_suffix_is_not_test_path(self) -> None:
        self.assertFalse(is_test_path("Sources/App/SpeedTest.swift", self._cfg()))

    def test_not_test_globs_wins(self) -> None:
        cfg = self._cfg('[paths]\nnot_test_globs = ["automation/**"]\n')
        self.assertFalse(is_test_path("automation/login.spec.ts", cfg))
        self.assertTrue(is_test_path("src/login.spec.ts", cfg))

    def test_test_globs_replace_builtin(self) -> None:
        cfg = self._cfg('[paths]\ntest_globs = ["qa/**"]\n')
        self.assertFalse(is_test_path("tests/x.py", cfg))
        self.assertTrue(is_test_path("qa/x.py", cfg))

    def test_rust_item_attr(self) -> None:
        block, entry = self._block_and_entry("#[tokio::test]\nasync fn t() {}\n", "src/lib.rs", "t")
        self.assertTrue(is_test_item(block, entry))
        block, entry = self._block_and_entry("fn f() {}\n", "src/lib.rs", "f")
        self.assertFalse(is_test_item(block, entry))

    def test_rust_cfg_test_module(self) -> None:
        source = "#[cfg(test)]\nmod tests {\n    fn helper() {}\n}\n"
        block, entry = self._block_and_entry(source, "src/lib.rs", "helper")
        self.assertTrue(is_test_item(block, entry))

    def test_swift_xctest_item(self) -> None:
        source = "class FooTests: XCTestCase {\n    func testLogin() {}\n}\n"
        block, entry = self._block_and_entry(source, "App/Tests/FooTests.swift", "testLogin")
        self.assertTrue(is_test_item(block, entry))
        block, entry = self._block_and_entry(
            "class Foo {\n    func login() {}\n}\n", "App/Foo.swift", "login"
        )
        self.assertFalse(is_test_item(block, entry))

    def test_swift_test_attr(self) -> None:
        block, entry = self._block_and_entry(
            "import Testing\n@Test func login() {}\n", "App/Login.swift", "login"
        )
        self.assertTrue(is_test_item(block, entry))

    def test_paths_must_be_string_lists(self) -> None:
        _, err = load_config_from_toml('[paths]\ntest_globs = "x"\n', "")
        self.assertIn("Invalid topdown.toml", err or "")
        self.assertIn("test_globs", err or "")
        self.assertIn("list of strings", err or "")

    def test_glob_double_star_spans_any_depth(self) -> None:
        self.assertTrue(glob_match("**/*_tests.rs", "editor_tests.rs"))
        self.assertTrue(glob_match("**/*_tests.rs", "a/b/editor_tests.rs"))
        self.assertTrue(glob_match("tests/**", "tests/a/b.rs"))
        self.assertFalse(glob_match("tests/**", "src/tests.rs"))
        self.assertFalse(glob_match("*.rs", "a/b.rs"))

    def test_rust_attr_does_not_leak_to_next_item(self) -> None:
        source = "#[test] fn a() {}\nfn b() {}\n"
        block, entry = self._block_and_entry(source, "src/lib.rs", "a")
        self.assertTrue(is_test_item(block, entry))
        block, entry = self._block_and_entry(source, "src/lib.rs", "b")
        self.assertFalse(is_test_item(block, entry))

    def test_swift_attr_does_not_leak_to_next_item(self) -> None:
        source = "import Testing\n@Test func a() {}\nfunc b() {}\n"
        block, entry = self._block_and_entry(source, "App/Login.swift", "a")
        self.assertTrue(is_test_item(block, entry))
        block, entry = self._block_and_entry(source, "App/Login.swift", "b")
        self.assertFalse(is_test_item(block, entry))

    def test_rust_multiline_and_blank_line_attr(self) -> None:
        source = '#[tokio::test(\n    flavor = "multi_thread"\n)]\nasync fn t() {}\n'
        block, entry = self._block_and_entry(source, "src/lib.rs", "t")
        self.assertTrue(is_test_item(block, entry))
        block, entry = self._block_and_entry("#[test]\n\nfn t() {}\n", "src/lib.rs", "t")
        self.assertTrue(is_test_item(block, entry))

    def test_rust_bench_attr(self) -> None:
        block, entry = self._block_and_entry("#[bench]\nfn b() {}\n", "benches/perf.rs", "b")
        self.assertTrue(is_test_item(block, entry))

    def test_rust_rstest_attr(self) -> None:
        block, entry = self._block_and_entry("#[rstest]\nfn t() {}\n", "src/lib.rs", "t")
        self.assertTrue(is_test_item(block, entry))

    def test_editor_tests_rs_unwrap_exempt(self) -> None:
        found = self._check("fn t() { x.unwrap(); }\n", "src/editor_tests.rs")
        self.assertFalse(_has(found, "LLM-02", "panic-unwrap"))

    def test_cfg_test_mod_unwrap_exempt(self) -> None:
        source = "#[cfg(test)] mod tests { #[test] fn t() { x.unwrap(); } }\n"
        found = self._check(source, "src/lib.rs")
        self.assertFalse(_has(found, "LLM-02", "panic-unwrap"))

    def test_rust_test_item_vague_names_exempt(self) -> None:
        # The #[test] fn is 19 code lines, past the 15-line scope gate, so only the test-item
        # exemption can clear its `data` (line 2). The plain fn `f` is flagged at line 21.
        padding = "    let _ = 0;\n" * 16
        source = (
            "#[test]\nfn t(data: i32) {\n    assert!(data > 0);\n" + padding + "}\n"
            "fn f(data: i32) -> i32 {\n" + padding + "    data\n}\n"
        )
        found = self._check(source, "src/lib.rs")
        vague = [v.line for v in found if v.rule == "LLM-03" and v.category == "vague-name"]
        self.assertEqual(vague, [21])

    def test_rust_test_item_skips_llm07_branching(self) -> None:
        body = "{\n    if cfg!(test) {\n        x();\n    }\n}\n"
        found = self._check(f"#[test]\nfn t() {body}fn f() {body}", "src/lib.rs")
        self.assertEqual([v.line for v in found if v.rule == "LLM-07"], [8])

    def test_not_test_globs_reenables_rules(self) -> None:
        cfg = '[paths]\nnot_test_globs = ["automation/**"]\n'
        found = self._check("// TODO fix this\nconst a = 1;\n", "automation/run.spec.ts", cfg)
        self.assertTrue(_has(found, "LLM-06", "unlinked-todo"))
