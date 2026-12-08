"""Pins the single-parse ParsedFile IR, rule registry skeleton, runner, and CLI spine (Task 0.2)."""

from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from topdown.core.config import load_config_from_toml
from topdown.core.ir import parser_loader
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import (
    ParsedBlock,
    ParsedFile,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.rules.registry import BlockRule, FileRule, evaluate_parsed_file

PY_SOURCE = (
    "import os\n"
    "from pkg.mod import thing\n"
    "\n"
    "# [entry] Entry\n"
    "def main() -> int:\n"
    "    return helper()\n"
    "\n"
    "\n"
    "# [L1] Lookalike leaf\n"
    "def helper() -> int:\n"
    '    # topdown-ignore(LLM-03, reason="demo for tests")\n'
    "    return 1\n"
    "\n"
    "\n"
    "class Box:\n"
    "    def method(self) -> int:\n"
    "        return 2\n"
)
RUST_SOURCE = (
    "use std::fs;\n"
    "mod declared;\n"
    "\n"
    "fn prod() -> i32 {\n"
    "    1\n"
    "}\n"
    "\n"
    "#[cfg(test)]\n"
    "mod tests {\n"
    "    fn helper() {\n"
    "        let _ = 1;\n"
    "    }\n"
    "}\n"
    "\n"
    "fn tail() {}\n"
)
SVELTE_SOURCE = (
    '<script module lang="ts">\n'
    "  export const shared = 1;\n"
    "</script>\n"
    "<script>\n"
    "  function onClick() { return shared; }\n"
    "</script>\n"
    "<button>{label}</button>\n"
)


def _build(source: str, name: str) -> ParsedFile:
    return build_parsed_file(source, name, f"/abs/{name}")


def _config(toml_text: str | None = None):
    cfg, err = load_config_from_toml(toml_text, "/repo")
    assert err is None
    return cfg


class ParserLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        parser_loader.clear_parser_cache()
        self.addCleanup(parser_loader.clear_parser_cache)

    def test_all_supported_languages_load(self) -> None:
        for lang in ("python", "typescript", "tsx", "javascript", "rust", "go", "swift", "svelte"):
            parser, err = parser_loader.get_language_parser(lang)
            self.assertIsNone(err, lang)
            self.assertIsNotNone(parser, lang)

    def test_explicit_wheel_is_used_without_language_pack(self) -> None:
        with mock.patch.object(parser_loader, "_pack_language", side_effect=RuntimeError("pack")):
            parser, err = parser_loader.get_language_parser("python")
        self.assertIsNone(err)
        self.assertIsNotNone(parser)

    def test_unavailable_grammar_returns_structured_error(self) -> None:
        with (
            mock.patch.object(
                parser_loader.importlib, "import_module", side_effect=ImportError("x")
            ),
            mock.patch.object(
                parser_loader, "_pack_language", side_effect=RuntimeError("DownloadError")
            ),
        ):
            parser, err = parser_loader.get_language_parser("python")
        self.assertIsNone(parser)
        self.assertIsNotNone(err)
        self.assertIn("topdown doctor", err or "")

    def test_unknown_language_never_raises(self) -> None:
        parser, err = parser_loader.get_language_parser("not-a-language")
        self.assertIsNone(parser)
        self.assertIsNotNone(err)


class BuilderTests(unittest.TestCase):
    def test_python_block_facts(self) -> None:
        parsed = _build(PY_SOURCE, "pkg/app.py")
        self.assertEqual(parsed.rel_posix_path, "pkg/app.py")
        self.assertEqual(parsed.abs_path_str, "/abs/pkg/app.py")
        self.assertEqual(parsed.raw_source, PY_SOURCE)
        self.assertEqual(parsed.parse_errors, ())
        (block,) = parsed.blocks
        self.assertIsNone(block.script_kind)
        self.assertEqual([f.name for f in block.top_functions], ["main", "helper"])
        self.assertEqual([f.name for f in block.member_functions], ["method"])
        self.assertEqual(block.imports, ((1, "os"), (2, "pkg.mod")))
        self.assertEqual(block.declared_tags[("main", 5)], 0)
        self.assertIsNone(block.declared_tags[("helper", 10)])
        self.assertEqual(len(block.lookalike_tags), 1)
        self.assertEqual(block.lookalike_tags[0].text, "[L1]")
        self.assertEqual(block.call_graph[("main", 5)], {("helper", 10)})
        self.assertIn(4, block.line_comment_lines)
        self.assertIn(11, block.directives)
        self.assertTrue(block.directives[11].has_reason)
        self.assertEqual(block.directives[11].rules, frozenset({"LLM-03"}))
        self.assertEqual(block.cfg_test_lines, frozenset())
        self.assertEqual(block.external_text, "")

    def test_typescript_and_javascript(self) -> None:
        ts = _build("import x from './a';\nexport function f(): number {\n  return 1;\n}\n", "a.ts")
        self.assertEqual([f.name for f in ts.blocks[0].top_functions], ["f"])
        self.assertEqual(ts.blocks[0].imports, ((1, "./a"),))
        js = _build("const g = () => {\n  return 1;\n};\nfunction h() {}\n", "a.js")
        self.assertEqual([f.name for f in js.blocks[0].top_functions], ["g", "h"])

    def test_go_swift_rust_parse(self) -> None:
        go = _build('package main\nimport "os"\nfunc main() {}\n', "m.go")
        self.assertEqual([f.name for f in go.blocks[0].top_functions], ["main"])
        swift = _build("import Foundation\nfunc run() {}\n", "m.swift")
        self.assertEqual([f.name for f in swift.blocks[0].top_functions], ["run"])
        self.assertEqual(swift.blocks[0].imports, ((1, "Foundation"),))
        rust = _build(RUST_SOURCE, "lib.rs")
        self.assertEqual(rust.blocks[0].imports, ((1, "std::fs"),))

    def test_rust_cfg_test_mod_is_masked_precisely(self) -> None:
        (block,) = _build(RUST_SOURCE, "lib.rs").blocks
        self.assertEqual(block.cfg_test_lines, frozenset(range(8, 14)))
        self.assertEqual(block.inline_mods, ("declared",))
        self.assertNotIn(4, block.cfg_test_lines)
        self.assertNotIn(15, block.cfg_test_lines)

    def test_svelte_blocks_and_external_text(self) -> None:
        parsed = _build(SVELTE_SOURCE, "App.svelte")
        self.assertEqual(parsed.parse_errors, ())
        self.assertEqual([b.script_kind for b in parsed.blocks], ["module", "instance"])
        module_block, instance_block = parsed.blocks
        self.assertEqual(module_block.spec.name, "typescript")
        self.assertEqual(instance_block.spec.name, "javascript")
        self.assertIn("<button>", module_block.external_text)
        self.assertIn("onClick", module_block.external_text)
        self.assertIn("shared", instance_block.external_text)
        self.assertEqual(instance_block.top_functions[0].start_line, 5)

    def test_svelte_malformed_reports_parse_error_without_raising(self) -> None:
        parsed = _build("<script>\n  function (\n</script>\n", "Bad.svelte")
        # Unified: a script syntax error keeps the partial block and reports the diagnostic
        self.assertEqual(len(parsed.blocks), 1)
        self.assertEqual(len(parsed.parse_errors), 1)
        self.assertIn("Bad.svelte:2", parsed.parse_errors[0])
        self.assertIn("syntax error", parsed.parse_errors[0])

    def test_unsupported_extension_has_no_blocks(self) -> None:
        parsed = _build("hello", "notes.txt")
        self.assertEqual(parsed.blocks, ())


def _flag_rule(block: ParsedBlock, _config_arg: object) -> RuleOutcome:
    lines = tuple(ln for ln in (12, 16) if ln <= len(block.raw_lines))
    found = tuple(Violation(block.file_path, ln, "LLM-03", "flag", "vague-name") for ln in lines)
    return RuleOutcome(found, frozenset())


def _file_rule(parsed: ParsedFile, _config_arg: object) -> RuleOutcome:
    return RuleOutcome((Violation(parsed.rel_posix_path, 1, "CANON-02", "file"),), frozenset())


class RegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parsed = _build(PY_SOURCE, "pkg/app.py")
        self.block_rules = (BlockRule(RuleSpec("LLM-03", "vague-name"), _flag_rule),)

    def test_empty_registry_runs_clean(self) -> None:
        self.assertEqual(
            evaluate_parsed_file(self.parsed, _config(), block_rules=(), file_rules=()), ()
        )

    def test_waived_violation_dropped_and_unwaived_kept(self) -> None:
        result = evaluate_parsed_file(self.parsed, _config(), block_rules=self.block_rules)
        self.assertEqual([v.line for v in result], [16])

    def test_unused_waiver_reports_stale(self) -> None:
        source = '# topdown-ignore(LLM-03, reason="x for tests")\nvalue = 1\n'
        parsed = _build(source, "a.py")
        result = evaluate_parsed_file(parsed, _config(), block_rules=self.block_rules)
        self.assertEqual(
            [(v.rule, v.category, v.line) for v in result], [("CANON-08", "stale-waiver", 1)]
        )

    def test_stale_waiver_disabled_by_config(self) -> None:
        parsed = _build('# topdown-ignore(LLM-03, reason="x for tests")\nvalue = 1\n', "a.py")
        cfg = _config('[rules]\n"CANON-08/stale-waiver" = false\n')
        self.assertEqual(evaluate_parsed_file(parsed, cfg, block_rules=self.block_rules), ())

    def test_missing_reason_reported(self) -> None:
        parsed = _build("# topdown-ignore(LLM-03)\nvalue = 1\n", "a.py")
        result = evaluate_parsed_file(parsed, _config())
        self.assertEqual([(v.rule, v.category) for v in result], [("CANON-08", "missing-reason")])

    def test_disabled_rule_is_not_run(self) -> None:
        cfg = _config('[rules]\n"LLM-03" = false\n')
        self.assertEqual(evaluate_parsed_file(self.parsed, cfg, block_rules=self.block_rules), ())

    def test_file_rule_runs_once_per_file(self) -> None:
        rules = (FileRule(RuleSpec("CANON-02"), _file_rule),)
        result = evaluate_parsed_file(self.parsed, _config(), block_rules=(), file_rules=rules)
        self.assertEqual([(v.rule, v.line) for v in result], [("CANON-02", 1)])

    def test_decorated_function_header_waiver(self) -> None:
        source = (
            '# topdown-ignore(LLM-03, reason="x for tests")\n@decorator\ndef fn():\n    return 1\n'
        )
        parsed = _build(source, "a.py")

        def at_body(block: ParsedBlock, _cfg: object) -> RuleOutcome:
            return RuleOutcome(
                (Violation(block.file_path, 3, "LLM-03", "m", "vague-name"),), frozenset()
            )

        result = evaluate_parsed_file(
            parsed, _config(), block_rules=(BlockRule(RuleSpec("LLM-03", "vague-name"), at_body),)
        )
        self.assertEqual(result, ())


class RunnerAndCliTests(unittest.TestCase):
    def test_help_and_version_exit_zero(self) -> None:
        from topdown.shell.cli import main_entry

        self.assertEqual(main_entry(["--help"]), 0)
        self.assertEqual(main_entry(["--version"]), 0)
        self.assertEqual(main_entry(["check", "--help"]), 0)

    def test_python_dash_m_help(self) -> None:
        import subprocess
        import sys

        proc = subprocess.run(
            [sys.executable, "-m", "topdown", "--version"], capture_output=True, text=True
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("topdown", proc.stdout)

    def test_bare_paths_and_check_subcommand_agree(self) -> None:
        from topdown.shell.cli import main_entry

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "ok.py").write_text("def only() -> int:\n    return 1\n", encoding="utf-8")
            self.assertEqual(main_entry([tmp]), 0)
            self.assertEqual(main_entry(["check", tmp]), 0)
            self.assertEqual(main_entry(["--json", tmp]), 0)
            self.assertEqual(main_entry([str(Path(tmp, "missing"))]), 2)

    def test_runner_discovery_skips_dirs_and_parses_once(self) -> None:
        from topdown.shell import runner

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "node_modules").mkdir()
            (root / "node_modules" / "x.js").write_text("function a() {}\n", encoding="utf-8")
            (root / "a.py").write_text("def a() -> int:\n    return 1\n", encoding="utf-8")
            with contextlib.chdir(root):  # zero-config path base is the CWD
                session, err = runner.scan_paths((str(root),))
            self.assertIsNone(err)
            assert session is not None
            self.assertEqual([p.rel_posix_path for p in session.parsed], ["a.py"])
            self.assertIn("node_modules", runner.SKIP_DIRS)

    def test_git_churn_outside_repo_is_empty(self) -> None:
        from topdown.shell.runner import collect_git_churn

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(collect_git_churn(Path(tmp)), {})
