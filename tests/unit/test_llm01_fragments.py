"""LLM-01 fragments: trampoline and single-use-tiny shapes, and the LLM-05/gaming-name overlap."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import llm01_fragments, llm05_gaming
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()
BOTH = (*llm01_fragments.BLOCK_RULES, *llm05_gaming.BLOCK_RULES)


def src(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def fragment_hits(source: str, path: str, rules: tuple[object, ...]) -> list[tuple[int, str]]:
    parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)
    found = evaluate_parsed_file(parsed, DEFAULT, block_rules=rules, file_rules=())
    return [(violation.line, violation.category or "") for violation in found]


def llm01_hits(source: str, path: str) -> list[tuple[int, str]]:
    return fragment_hits(source, path, llm01_fragments.BLOCK_RULES)


def padded_helper(count: int) -> str:
    assignments = [f"    v{index} = value + {index}" for index in range(count - 1)]
    return src("def _wide(value):", *assignments, f"    return v{count - 2}")


class TrampolineTests(unittest.TestCase):
    def test_trampoline_flagged(self) -> None:
        source = src(
            "def forward(alpha, beta):",
            "    return impl(alpha, beta)",
            "",
            "def impl(alpha, beta):",
            "    return alpha + beta",
        )
        self.assertEqual(llm01_hits(source, "src/fwd.py"), [(1, "trampoline")])

    def test_trampoline_reordered_args_flagged(self) -> None:
        source = src(
            "def forward(alpha, beta):",
            "    return impl(beta=beta, alpha=alpha)",
            "",
            "def impl(alpha, beta):",
            "    return alpha + beta",
        )
        self.assertEqual(llm01_hits(source, "src/fwd.py"), [(1, "trampoline")])

    def test_adds_arg_not_trampoline(self) -> None:
        source = src(
            "def forward(alpha):",
            "    return impl(alpha, 2)",
            "",
            "def impl(alpha, beta):",
            "    return alpha + beta",
        )
        self.assertEqual(llm01_hits(source, "src/fwd.py"), [])

    def test_imposed_trait_impl_not_trampoline(self) -> None:
        trait = src(
            "trait Scale {",
            "    fn scale(factor: f64) -> f64;",
            "}",
            "struct Square;",
            "impl Scale for Square {",
            "    fn scale(factor: f64) -> f64 {",
            "        scale_square(factor)",
            "    }",
            "}",
            "fn scale_square(factor: f64) -> f64 {",
            "    factor * 2.0",
            "}",
        )
        inherent = trait.replace("impl Scale for Square", "impl Square")
        self.assertNotIn("trampoline", [category for _, category in llm01_hits(trait, "src/s.rs")])
        self.assertIn("trampoline", [category for _, category in llm01_hits(inherent, "src/s.rs")])


class SingleUseTinyTests(unittest.TestCase):
    def test_single_use_tiny_flagged(self) -> None:
        source = src(
            "def render(value):",
            "    line = _format_line(value)",
            "    return line.upper()",
            "",
            "def _format_line(value):",
            "    text = str(value)",
            "    return text + '!'",
        )
        self.assertEqual(llm01_hits(source, "src/r.py"), [(5, "single-use-tiny")])

    def test_two_callers_ok(self) -> None:
        source = src(
            "def render(value):",
            "    line = _format_line(value)",
            "    return line.upper()",
            "",
            "def shout(value):",
            "    return _format_line(value).upper()",
            "",
            "def _format_line(value):",
            "    text = str(value)",
            "    return text + '!'",
        )
        self.assertEqual(llm01_hits(source, "src/r.py"), [])

    def test_branching_helper_ok(self) -> None:
        source = src(
            "def render(value):",
            "    line = _pick(value)",
            "    return line * 2",
            "",
            "def _pick(value):",
            "    if value:",
            "        return 1",
            "    return 2",
        )
        self.assertEqual(llm01_hits(source, "src/r.py"), [])

    def test_exported_ok(self) -> None:
        source = src(
            "export function render(value: number): number {",
            "  const line = formatLine(value);",
            "  return line * 2;",
            "}",
            "",
            "export function formatLine(value: number): number {",
            "  const text = value * 3;",
            "  return text + 1;",
            "}",
        )
        self.assertEqual(llm01_hits(source, "src/r.ts"), [])

    def test_four_lines_ok(self) -> None:
        source = src(
            "def render(value):",
            "    line = _wide(value)",
            "    return line * 2",
            "",
        ) + padded_helper(4)
        self.assertEqual(llm01_hits(source, "src/r.py"), [])


class GamingOverlapTests(unittest.TestCase):
    def test_gaming_name_hit_is_not_also_single_use(self) -> None:
        source = src(
            "def build(value):",
            "    line = _render_helper(value)",
            "    return line.upper()",
            "",
            "def _render_helper(value):",
            "    return str(value) + '!'",
        )
        self.assertEqual(fragment_hits(source, "src/b.py", BOTH), [(5, "gaming-name")])

    def test_four_line_gaming_helper_is_not_single_use(self) -> None:
        source = src(
            "def build(value):",
            "    line = _render_helper(value)",
            "    return line * 2",
            "",
        ) + padded_helper(4).replace("def _wide", "def _render_helper")
        self.assertEqual(fragment_hits(source, "src/b.py", BOTH), [(5, "gaming-name")])


if __name__ == "__main__":
    unittest.main()
