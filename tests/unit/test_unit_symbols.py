"""Violation.symbol: stable finding identity (Task 0.19)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.unit_symbols import unit_spans
from topdown.core.rules.registry import evaluate_parsed_file

REPO_ROOT = Path(__file__).resolve().parents[2]


def symbols_of(source: str, path: str) -> list[str]:
    parsed = build_parsed_file(source, path, path)
    return [span.symbol for block in parsed.blocks for span in unit_spans(block)]


class UnitSymbolTests(unittest.TestCase):
    def test_free_function_symbol(self) -> None:
        self.assertEqual(symbols_of("def run():\n    return 1\n", "a.py"), ["run"])

    def test_method_symbol(self) -> None:
        source = "class A:\n    def f(self):\n        return 1\n"
        self.assertEqual(symbols_of(source, "a.py"), ["A", "A.f"])

    def test_rust_trait_symbol(self) -> None:
        source = "impl Display for A {\n    fn fmt(&self) {}\n}\n"
        self.assertIn("A as Display::fmt", symbols_of(source, "a.rs"))

    def test_overload_suffix(self) -> None:
        source = "function f(a: number): void;\nfunction f(a: number, b: number): void;\n"
        self.assertEqual(symbols_of(source, "a.ts"), ["f/1", "f/2"])

    def test_closure_ordinal(self) -> None:
        source = "function run() {\n  const one = [1].map(x => x);\n  return [2].map(x => x);\n}\n"
        self.assertEqual(symbols_of(source, "a.ts"), ["run", "run#1", "run#2"])

    def test_swift_overload_labels(self) -> None:
        source = "func f(a: Int) {}\nfunc f(a: Int, b: Int) {}\n"
        self.assertEqual(symbols_of(source, "a.swift"), ["f/a:", "f/a:b:"])

    def test_go_method_receiver(self) -> None:
        source = "package p\nfunc (r *Box) Open() {}\n"
        self.assertEqual(symbols_of(source, "a.go"), ["Box.Open"])

    def test_default_export_arrow_is_default(self) -> None:
        self.assertEqual(symbols_of("export default () => {};\n", "a.ts"), ["default"])

    def test_default_class_members_are_qualified(self) -> None:
        source = "export default class {\n  m() {}\n}\n"
        self.assertEqual(symbols_of(source, "a.ts"), ["default", "default.m"])

    def test_object_literal_members_take_the_binding_name(self) -> None:
        source = "const cfg = {\n  m() {},\n  n: () => 1,\n};\n"
        self.assertEqual(symbols_of(source, "a.ts"), ["cfg.m", "cfg.n"])

    def test_named_class_field_arrow_uses_field_name(self) -> None:
        source = "class C {\n  f = () => 1;\n}\n"
        self.assertEqual(symbols_of(source, "a.ts"), ["C", "C.f"])

    def test_overload_suffix_is_stable_when_a_sibling_is_added(self) -> None:
        one = "func f(a: Int) {}\n"
        two = "func f(a: Int) {}\nfunc f(a: Int, b: Int) {}\n"
        self.assertEqual(symbols_of(one, "a.swift"), ["f/a:"])
        self.assertEqual(symbols_of(two, "a.swift")[0], "f/a:")
        sigs = "function f(a: number): void;\nfunction f(a: number, b: number): void;\n"
        self.assertEqual(
            symbols_of(sigs, "a.ts")[0], symbols_of(sigs.split(";")[0] + ";", "a.ts")[0]
        )

    def test_duplicate_definitions_gain_declaration_order(self) -> None:
        source = "def f():\n    return 1\ndef f():\n    return 2\n"
        self.assertEqual(symbols_of(source, "a.py"), ["f", "f~2"])

    def test_svelte_module_script_symbols_are_prefixed(self) -> None:
        source = (
            "<script module>\nfunction f() {}\n</script>\n<script>\nfunction f() {}\n</script>\n"
        )
        self.assertEqual(symbols_of(source, "App.svelte"), ["module:f", "f"])

    def test_module_level_finding_uses_module(self) -> None:
        source = "VALUE = 1\n" * 1500
        parsed = build_parsed_file(source, "a.py", "a.py")
        found = evaluate_parsed_file(parsed, TopdownConfig())
        self.assertTrue(found)
        self.assertTrue(all(entry.symbol == "<module>" for entry in found))

    def test_json_has_symbol(self) -> None:
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad.py"
            target.write_text("def leaf(v: str) -> str:\n    return v\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "topdown", "check", "--json", str(target)],
                capture_output=True,
                text=True,
                env=env,
                cwd=tmp,
                check=False,
            )
        rows = json.loads(result.stdout)["violations"]
        self.assertTrue(rows)
        self.assertTrue(all("symbol" in row for row in rows))
        self.assertEqual(rows[0]["symbol"], "leaf")


if __name__ == "__main__":
    unittest.main()
