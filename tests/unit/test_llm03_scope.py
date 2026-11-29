"""LLM-03 vague-name scope gate (R12): flagged only past 15 code lines; imposed params exempt.

A binding's scope runs from the binding to the last line of its enclosing scope owner. The
single-char rule is not scope-gated, so one-letter names stay flagged at any length.
"""

# ruff: noqa: E501
from __future__ import annotations

import unittest

from ._oracle import NO_TIER_TAGS_TOML, check_source

PY_PAD = "    _ = 0\n"
TS_PAD = "  void 0;\n"
RUST_PAD = "        let _ = 0;\n"
SWIFT_PAD = "        _ = 0\n"


def vague_pairs(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [
        (entry.line, entry.message.split("'")[1])
        for entry in found
        if (entry.rule, entry.category) == ("LLM-03", "vague-name")
    ]


def single_names(source: str, path: str) -> list[str]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [
        entry.message.split("'")[1]
        for entry in found
        if (entry.rule, entry.category) == ("LLM-03", "single-char")
    ]


def py_function(filler: int) -> str:
    """Binding on line 2; scope code lines = filler + 2 (binding line, filler, return)."""
    return "def run(items):\n    data = len(items)\n" + PY_PAD * filler + "    return data\n"


def ts_function(filler: int) -> str:
    """Binding on line 2; scope code lines = filler + 3 (binding, filler, return, closing brace)."""
    return (
        "export function run(items: number[]): number {\n  const data = items.length;\n"
        + TS_PAD * filler
        + "  return data;\n}\n"
    )


class ScopeBoundaryTests(unittest.TestCase):
    def test_python_fifteen_code_lines_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(py_function(13), "run.py"), [])

    def test_python_sixteen_code_lines_is_flagged(self) -> None:
        self.assertEqual(vague_pairs(py_function(14), "run.py"), [(2, "data")])

    def test_typescript_fifteen_code_lines_is_exempt(self) -> None:
        self.assertEqual(vague_pairs(ts_function(12), "run.ts"), [])

    def test_typescript_sixteen_code_lines_is_flagged(self) -> None:
        self.assertEqual(vague_pairs(ts_function(13), "run.ts"), [(2, "data")])

    def test_blank_and_comment_lines_do_not_count(self) -> None:
        source = "def run(items):\n    data = len(items)\n" + "\n    # padding note\n" * 20
        source += "    return data\n"
        self.assertEqual(vague_pairs(source, "run.py"), [])

    def test_docstring_lines_do_not_count(self) -> None:
        # Parameter on line 1: 16 code lines with the docstring, 13 without it, so exempt.
        source = (
            'def run(data):\n    """Doc line one.\n\n    More doc.\n    """\n'
            + PY_PAD * 11
            + "    return 1\n"
        )
        self.assertEqual(vague_pairs(source, "doc.py"), [])

    def test_module_level_span_runs_to_end_of_file(self) -> None:
        self.assertEqual(vague_pairs("data = 1\n" + PY_PAD * 14, "mod.py"), [])
        self.assertEqual(vague_pairs("data = 1\n" + PY_PAD * 15, "mod.py"), [(1, "data")])

    def test_local_in_short_block_measured_to_function_end(self) -> None:
        source = "def run(flag):\n    if flag:\n        data = 1\n" + PY_PAD * 14 + "    return 0\n"
        self.assertEqual(vague_pairs(source, "block.py"), [(3, "data")])


class SingleCharNotGatedTests(unittest.TestCase):
    def test_short_scope_single_char_param_still_flagged(self) -> None:
        self.assertEqual(single_names("def square(x):\n    return x\n", "sq.py"), ["x"])


class ImposedSignatureParamTests(unittest.TestCase):
    def test_swift_override_param_exempt_local_and_other_method_flagged(self) -> None:
        source = (
            "class Base {\n    func send(data: Int) {}\n}\n"
            "class Child: Base {\n"
            "    override func send(data: Int) {\n"
            "        let result = data\n" + SWIFT_PAD * 15 + "    }\n"
            "    func other(data: String) {\n" + SWIFT_PAD * 15 + "    }\n"
            "}\n"
        )
        self.assertEqual(vague_pairs(source, "Child.swift"), [(6, "result"), (23, "data")])

    def test_typescript_implements_member_param_exempt_other_method_flagged(self) -> None:
        source = (
            "interface Sink {\n  write(data: string): void;\n}\n"
            "class FileSink implements Sink {\n"
            "  write(data: string): void {\n" + TS_PAD * 15 + "  }\n"
            "  flush(data: string): void {\n" + TS_PAD * 15 + "  }\n"
            "}\n"
        )
        self.assertEqual(vague_pairs(source, "sink.ts"), [(22, "data")])

    def test_rust_trait_impl_param_exempt_inherent_impl_flagged(self) -> None:
        source = (
            "trait Sink {\n    fn write(&self, data: i32) -> i32;\n}\n"
            "struct File;\n"
            "impl Sink for File {\n"
            "    fn write(&self, data: i32) -> i32 {\n" + RUST_PAD * 15 + "        data\n    }\n}\n"
            "impl File {\n"
            "    fn read(&self, data: i32) -> i32 {\n" + RUST_PAD * 15 + "        data\n    }\n}\n"
        )
        self.assertEqual(vague_pairs(source, "file.rs"), [(26, "data")])


if __name__ == "__main__":
    unittest.main()
