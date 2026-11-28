"""CANON-01 function band in body code lines: fn-target (warn) and fn-lines (block) (Task 0.9)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedBlock, Violation
from topdown.core.rules.canon01_size import function_band_violations


def _block(source: str, path: str) -> ParsedBlock:
    return build_parsed_file(source, path, "").blocks[0]


def _fn_violations(source: str, path: str = "src/mod.py") -> list[Violation]:
    return function_band_violations(_block(source, path), TopdownConfig())


def _categories(found: list[Violation]) -> list[str | None]:
    return [entry.category for entry in found]


def _python_fn(name: str, code_lines: int) -> str:
    body = ["    total = 0", *("    total += 1" for _ in range(code_lines - 2)), "    return total"]
    return f"def {name}() -> int:\n" + "\n".join(body) + "\n"


class FunctionBandTests(unittest.TestCase):
    def test_blank_and_comment_lines_not_counted(self) -> None:
        lines = ["def f() -> int:", "    total = 0"]
        for _ in range(15):
            lines += ["", "    # keep the running total"]
        lines += [f"    total += {i}" for i in range(68)]
        lines.append("    return total")
        found = _fn_violations("\n".join(lines) + "\n")
        self.assertEqual(_categories(found), ["fn-target"])

    def test_docstring_and_signature_excluded(self) -> None:
        source = (
            "def wrapped(\n"
            "    alpha: int,\n"
            "    beta: int,\n"
            "    gamma: int,\n"
            "    delta: int,\n"
            ") -> int:\n"
            '    """Summary.\n'
            "    Detail line.\n"
            '    """\n'
            "    total = 0\n"
            + "".join("    total += 1\n" for _ in range(77))
            + "    return total\n"
        )
        found = _fn_violations(source)
        self.assertNotIn("fn-lines", _categories(found))
        self.assertEqual(_categories(found), ["fn-target"])

    def test_closure_lines_count(self) -> None:
        inner = [
            "  const scale = (value: number): number => {",
            *(f"    value += {i};" for i in range(38)),
            "    return value;",
            "  };",
        ]
        own = [f"  total += {i};" for i in range(49)]
        source = "\n".join(
            [
                "export function outer(): number {",
                "  let total = 0;",
                *own,
                *inner,
                "  return total;",
                "}",
            ]
        )
        found = _fn_violations(source + "\n", "src/mod.ts")
        outer = [entry for entry in found if "'outer'" in entry.message]
        self.assertEqual(_categories(outer), ["fn-lines"])

    def test_test_band(self) -> None:
        test_path = "tests/test_x.py"
        self.assertEqual(
            _categories(_fn_violations(_python_fn("test_big", 120), test_path)), ["fn-target"]
        )
        self.assertEqual(
            _categories(_fn_violations(_python_fn("test_huge", 160), test_path)), ["fn-lines"]
        )
        self.assertEqual(_categories(_fn_violations(_python_fn("big", 120))), ["fn-lines"])

    def test_target_message_never_says_extract(self) -> None:
        found = _fn_violations(_python_fn("f", 70))
        self.assertEqual(_categories(found), ["fn-target"])
        self.assertNotIn("extract", found[0].message.lower())

    def test_target_message_copy(self) -> None:
        found = _fn_violations(_python_fn("f", 70))
        self.assertEqual(
            found[0].message,
            "'f' is 70 body lines (target 60). Fine if it reads straight through. "
            "No change needed for this alone.",
        )

    def test_lines_message_copy(self) -> None:
        found = _fn_violations(_python_fn("f", 90))
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(
            found[0].message.startswith("'f' is 90 body lines (cap 80). Aim for about 60, not 79."),
            found[0].message,
        )


if __name__ == "__main__":
    unittest.main()
