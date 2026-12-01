"""Tier-1 Python engine checks that conformance JSON cannot express.

Finding-level expectations ("this Python snippet gives these violations") live in
tests/conformance/cases/python.json. What stays here: outline helper return shapes, parse-tree
waiver directives, Violation metadata defaults, and the unreadable-bytes exit (conformance case
files are text only, so raw invalid UTF-8 cannot be written there).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from topdown.core.models import Violation, format_rule_label

from ._oracle import outline_rows, parse, run_cli


class TestCheckPython(unittest.TestCase):
    def test_invalid_utf8_exits_2_without_a_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_utf8 = Path(tmp_dir) / "bad_utf8.py"
            bad_utf8.write_bytes(b"\xff\xfe\x00\x00")
            for flags in ((), ("--json",)):
                proc = run_cli(*flags, str(bad_utf8), cwd=Path(tmp_dir))
                self.assertEqual(proc.returncode, 2, msg=str(flags))
                self.assertIn("unreadable source file", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_overload_stubs_excluded_and_headers_absorbed(self) -> None:
        overloaded = (
            "import typing\n"
            "from typing import overload\n\n"
            "# [L0] Orchestrator\n"
            "def run_pipeline(raw_value: str) -> str:\n"
            "    return parse_value(raw_value.strip())\n\n"
            "# [L3] Leaf parser\n"
            '# topdown-ignore(CANON-03, reason="legacy overloaded positional signature")\n'
            "@overload\n"
            "def parse_value(val: int, p2: int, p3: int, x: int, p4: int) -> int: ...\n"
            "@typing.overload\n"
            "def parse_value(val: str, p2: int, p3: int, x: int, p4: int) -> str: ...\n"
            "def "
            "parse_value(val: "
            "int | str, p2: int = 0, p3: int = 0, extra: int = 0, more: int = 0) -> int | str:\n"
            "    return val if p2 or p3 or extra or more else val\n\n"
            "class Formatter:\n"
            '    # topdown-ignore(CANON-03, reason="legacy method overload")\n'
            "    @overload\n"
            "    def format_cell(self, raw: int, p2: int, p3: int, p4: int, p5: int) -> str: ...\n"
            "    @typing.overload\n"
            "    def format_cell(self, raw: str, p2: int, p3: int, p4: int, p5: int) -> str: ...\n"
            " "
            " "
            " "
            " "
            "def "
            "format_cell(self, raw: int | str, p2: int = 0, p3: int = 0, p4: int = 0, "
            "p5: int = 0) -> str:\n"
            "        return str(raw) if p2 or p3 or p4 or p5 else str(raw)\n"
        )
        outline = outline_rows(overloaded, "ov.py")
        self.assertEqual([entry["name"] for entry in outline], ["run_pipeline", "parse_value"])
        self.assertEqual(outline[1]["declared_tier"], "L3")

        non_contiguous = (
            "from typing import overload\n\n"
            "# [L3] Interrupted header\n"
            "@overload\n"
            "def parse_value(val: int) -> int: ...\n\n"
            "SENTINEL = 1\n\n"
            "def parse_value(val: int | str) -> int | str:\n"
            "    return val\n"
        )
        nc_outline = outline_rows(non_contiguous, "ov_nc.py")
        self.assertIsNone(nc_outline[0]["declared_tier"])

    def test_duplicate_top_level_names_are_isolated(self) -> None:
        dup_source = (
            "# [L0] Entrypoint\n"
            "def run_job(amount_cents: int) -> int:\n"
            "    return render_value(amount_cents + 1)\n\n"
            "# [L1] First variant\n"
            "def render_value(amount_cents: int) -> int:\n"
            "    return double_amount(amount_cents) + 1\n\n"
            "# [L3] Second variant\n"
            "def render_value(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n\n"
            "# [L3] Leaf\n"
            "def double_amount(amount_cents: int) -> int:\n"
            "    return amount_cents * 2\n"
        )
        outline = outline_rows(dup_source, "dup_names.py")
        self.assertEqual(len(outline), 4)
        self.assertEqual(outline[0]["callees"], ["render_value"])
        self.assertEqual(outline[1]["declared_tier"], "L1")
        self.assertEqual(outline[1]["callers"], ["run_job"])
        self.assertEqual(outline[1]["callees"], ["double_amount"])
        self.assertEqual(outline[2]["declared_tier"], "L3")
        self.assertEqual(outline[2]["callers"], ["run_job"])
        self.assertEqual(outline[2]["callees"], [])
        self.assertEqual(outline[3]["callers"], ["render_value"])

    def test_decorator_calls_excluded_from_local_calls(self) -> None:
        source = (
            "def make_decorator(config: dict[str, str]):\n"
            "    return lambda fn: fn if config else fn\n\n"
            "def build_config() -> dict[str, str]:\n"
            '    return {"mode": "strict"}\n\n'
            "def make_type() -> type[str]:\n"
            "    return str\n\n"
            "# [L0] Orchestrator\n"
            "@make_decorator(build_config())\n"
            "def run_handler(\n"
            "    raw_text: make_type(),\n"
            "    suffix: str = default_suffix(),\n"
            "    *,\n"
            "    prefix: str = default_prefix(),\n"
            ") -> make_type():\n"
            "    return prefix + finish_task(raw_text) + suffix\n\n"
            "# [L3] Leaf\n"
            "@make_decorator(build_config())\n"
            "def finish_task(raw_text: make_type()) -> make_type():\n"
            "    return raw_text.strip()\n\n"
            "# [L3] Default suffix\n"
            "def default_suffix() -> str:\n"
            '    return "!"\n\n'
            "# [L3] Default prefix\n"
            "def default_prefix() -> str:\n"
            '    return ">"\n'
        )
        outline = outline_rows(source, "dec_calls.py")
        handler_row = next(row for row in outline if row["name"] == "run_handler")
        finish_row = next(row for row in outline if row["name"] == "finish_task")
        self.assertEqual(
            handler_row["callees"], ["default_prefix", "default_suffix", "finish_task"]
        )
        self.assertEqual(finish_row["callees"], [])

    def test_violation_metadata_rendering_and_category_waivers(self) -> None:
        default_v = Violation("app.py", 1, "CANON-01", "msg")
        self.assertEqual((default_v.category, default_v.confidence), (None, "structural"))
        self.assertEqual(format_rule_label(default_v.rule, default_v.category), "[CANON-01]")
        self.assertEqual(format_rule_label("CANON-03", "arity"), "[CANON-03/arity]")
        self.assertEqual(format_rule_label("CANON-03", "tuple-width"), "[CANON-03/tuple-width]")

    def test_malformed_category_tokens_do_not_promote_to_rule_waivers(self) -> None:
        malformed_tokens = (
            "CANON-03/tuple_width",
            "CANON-03/TupleWidth",
            "CANON-03/arity/extra",
            "CANON-03/",
            "CANON-03-foo",
        )
        for token in malformed_tokens:
            src = (
                f'# topdown-ignore({token}, reason="malformed category for tests")\n'
                "def keep_tuple() -> tuple[int, int, int, int]:\n"
                "    return (1, 2, 3, 4)\n"
            )
            (block,) = parse(src, "malformed.py").blocks
            self.assertEqual(block.directives[1].rules, frozenset(), msg=token)
            self.assertFalse(block.directives[1].is_wildcard, msg=token)

        valid_src = (
            '# topdown-ignore(CANON-03, CANON-03/tuple-width, reason="valid comma for tests")\n'
            "def waived_tuple() -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n\n"
            '# topdown-ignore(reason="valid space and paren", (CANON-03 CANON-03/tuple-width))\n'
            "def waived_space_paren() -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n"
        )
        (valid_block,) = parse(valid_src, "valid.py").blocks
        for directive_line in (1, 5):
            valid_directive = valid_block.directives[directive_line]
            self.assertEqual(valid_directive.rules, frozenset({"CANON-03", "CANON-03/tuple-width"}))
            self.assertFalse(valid_directive.is_wildcard)


if __name__ == "__main__":
    unittest.main()
