"""CANON-01 function band in body code lines: fn-target (warn) and fn-lines (block) (Task 0.9)."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedBlock, Violation
from topdown.core.rules.canon01_size import (
    FN_LINES_MESSAGE,
    FN_TARGET_MESSAGE,
    file_band_violations,
    function_band_violations,
)

from ._oracle import check_source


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
            FN_TARGET_MESSAGE.format(name="f", count=70, target=60),
        )

    def test_lines_message_copy(self) -> None:
        found = _fn_violations(_python_fn("f", 90))
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(
            found[0].message
            == FN_LINES_MESSAGE.format(name="f", count=90, cap=80, target=60, below_cap=79),
            found[0].message,
        )


def _module(count: int) -> str:
    return "".join(f"value_{index} = {index}\n" for index in range(count))


def _rust(count: int) -> str:
    return "".join(f"pub fn r{index}() {{}}\n" for index in range(count))


def _file_categories(source: str, path: str = "src/mod.py") -> list[str | None]:
    found, _ = file_band_violations(_block(source, path), TopdownConfig())
    return _categories(found)


class FileBandTests(unittest.TestCase):
    def test_function_count_no_longer_flags(self) -> None:
        source = "".join(f"def f{index}() -> int: return {index}\n" for index in range(20))
        self.assertEqual(_file_categories(source), [])

    def test_file_target_python_400(self) -> None:
        self.assertEqual(_file_categories(_module(410)), ["file-target"])

    def test_file_lines_rust_1000(self) -> None:
        self.assertEqual(_file_categories(_rust(1001), "src/lib.rs"), ["file-lines"])
        self.assertEqual(_file_categories(_rust(600), "src/lib.rs"), ["file-target"])

    def test_cfg_test_excluded(self) -> None:
        tests = "#[cfg(test)]\nmod tests {\n" + "".join(
            f"    fn t{index}() {{}}\n" for index in range(300)
        )
        self.assertEqual(_file_categories(_rust(450) + tests + "}\n", "src/lib.rs"), [])

    def test_test_paths_are_exempt(self) -> None:
        self.assertEqual(_file_categories(_module(1200), "tests/test_big.py"), [])

    def test_file_bands_are_warn_level(self) -> None:
        found = check_source(_module(801), "src/mod.py", None)
        levels = {entry.category: entry.level for entry in found if entry.rule == "CANON-01"}
        self.assertEqual(levels, {"file-lines": "warn"})


def _band_keys(source: str, path: str = "src/mod.py") -> list[str]:
    found = check_source(source, path)
    return sorted(
        f"{entry.rule}/{entry.category}"
        for entry in found
        if entry.rule in {"CANON-01", "CANON-08"}
    )


class BandWaiverCoverageTests(unittest.TestCase):
    """A max-category waiver also covers its band's target; a target waiver never covers max."""

    def test_file_lines_waiver_covers_file_target_module(self) -> None:
        waiver = '# topdown-ignore(CANON-01/file-lines, reason="generated table for tests")\n'
        self.assertEqual(_band_keys(waiver + _module(500)), [])

    def test_fn_lines_waiver_covers_fn_target_function(self) -> None:
        waiver = '# topdown-ignore(CANON-01/fn-lines, reason="dispatch table for tests")\n'
        self.assertEqual(_band_keys(waiver + _python_fn("f", 70)), [])

    def test_file_target_waiver_does_not_cover_file_lines(self) -> None:
        waiver = '# topdown-ignore(CANON-01/file-target, reason="generated table for tests")\n'
        self.assertEqual(
            _band_keys(waiver + _module(900)), ["CANON-01/file-lines", "CANON-08/stale-waiver"]
        )


class ModuleAndSwiftUnitTests(unittest.TestCase):
    def test_module_unit_blocks_long_script(self) -> None:
        source = "".join(f"print({index})\n" for index in range(90))
        found = _fn_violations(source)
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(
            found[0].message.startswith("'<module>' is 90 body lines"), found[0].message
        )

    def test_module_unit_ignores_defs_imports_assignments(self) -> None:
        source = (
            "import os\n"
            "from pathlib import Path\n"
            + "".join(f"VALUE_{index} = {index}\n" for index in range(90))
            + "".join(f"def f{index}() -> int:\n    return {index}\n" for index in range(30))
            + "class Holder:\n"
            + "".join(f"    attr_{index} = {index}\n" for index in range(90))
        )
        self.assertEqual(_fn_violations(source), [])

    def test_module_docstring_not_counted(self) -> None:
        doc = '"""' + "\n".join(f"Line {index}." for index in range(90)) + '"""\n'
        self.assertEqual(_fn_violations(doc + "print(1)\n"), [])

    def test_swift_computed_body_banded(self) -> None:
        body = "".join(f"            total += {index}\n" for index in range(85))
        source = (
            "struct Screen: View {\n"
            "    var body: some View {\n" + body + "            return 0\n" + "    }\n" + "}\n"
        )
        found = _fn_violations(source, "Sources/Screen.swift")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'body' is 87 body lines"), found[0].message)

    def test_swift_init_banded(self) -> None:
        body = "".join(f"        total += {index}\n" for index in range(85))
        source = "struct Screen {\n    init() {\n" + body + "    }\n}\n"
        found = _fn_violations(source, "Sources/Screen.swift")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'init' is 86 body lines"), found[0].message)

    def test_swift_enum_computed_property_banded(self) -> None:
        body = "".join(f"        total += {index}\n" for index in range(85))
        source = (
            "enum Kind {\n    case a\n    var total: Int {\n"
            + body
            + "        return 0\n    }\n}\n"
        )
        found = _fn_violations(source, "Sources/Kind.swift")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'total' is 87 body lines"), found[0].message)

    def test_swift_deinit_banded(self) -> None:
        body = "".join(f"        total += {index}\n" for index in range(85))
        source = "final class Screen {\n    deinit {\n" + body + "    }\n}\n"
        found = _fn_violations(source, "Sources/Screen.swift")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'deinit' is 86 body lines"), found[0].message)

    def test_swift_explicit_get_set_measured_once(self) -> None:
        getter = "".join(f"            total += {index}\n" for index in range(40))
        setter = "".join(f"            total += {index}\n" for index in range(40))
        source = (
            "struct Screen {\n    var value: Int {\n        get {\n"
            + getter
            + "            return total\n        }\n        set {\n"
            + setter
            + "        }\n    }\n}\n"
        )
        found = _fn_violations(source, "Sources/Screen.swift")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'value' is 86 body lines"), found[0].message)

    def test_ts_export_default_expression_counts_toward_module(self) -> None:
        source = (
            "export default {\n"
            + "".join(f"  a{index}: {index},\n" for index in range(85))
            + "};\n"
        )
        found = _fn_violations(source, "src/config.ts")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(
            found[0].message.startswith("'<module>' is 87 body lines"), found[0].message
        )

    def test_ts_anonymous_default_function_banded_as_default(self) -> None:
        body = "".join(f"  total += {index};\n" for index in range(85))
        source = "export default function () {\n" + body + "  return total;\n}\n"
        found = _fn_violations(source, "src/mod.ts")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'default' is 87 body lines"), found[0].message)

    def test_ts_abstract_class_method_banded_module_stays_small(self) -> None:
        body = "".join(f"    total += {index};\n" for index in range(85))
        source = (
            "export default abstract class Screen {\n  run(): number {\n"
            + body
            + "    return 0;\n  }\n}\n"
        )
        found = _fn_violations(source, "src/screen.ts")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'run' is 87 body lines"), found[0].message)

    def test_ts_anonymous_default_class_methods_banded(self) -> None:
        body = "".join(f"    total += {index};\n" for index in range(85))
        source = "export default class {\n  run(): number {\n" + body + "    return 0;\n  }\n}\n"
        found = _fn_violations(source, "src/screen.ts")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'run' is 87 body lines"), found[0].message)

    def test_ts_export_default_interface_does_not_inflate_module(self) -> None:
        members = "".join(f"  field{index}: number;\n" for index in range(85))
        source = "export default interface Settings {\n" + members + "}\n"
        self.assertEqual(_fn_violations(source, "src/settings.ts"), [])

    def test_js_generator_function_banded(self) -> None:
        body = "".join(f"  total += {index};\n" for index in range(85))
        source = "function* gen() {\n" + body + "  return total;\n}\n"
        found = _fn_violations(source, "src/gen.js")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(found[0].message.startswith("'gen' is 87 body lines"), found[0].message)

    def test_ts_export_declarations_not_counted(self) -> None:
        source = "".join(f"export const v{index} = {index};\n" for index in range(90))
        self.assertEqual(_fn_violations(source + "export { v0 };\n", "src/mod.ts"), [])

    def test_svelte_script_top_level_forms_module_unit(self) -> None:
        script = "".join(f"  console.log({index});\n" for index in range(90))
        source = '<script lang="ts">\n  let count = 0;\n' + script + "</script>\n<h1>{count}</h1>\n"
        found = _fn_violations(source, "src/App.svelte")
        self.assertEqual(_categories(found), ["fn-lines"])
        self.assertTrue(
            found[0].message.startswith("'<module>' is 90 body lines"), found[0].message
        )

    def test_module_fn_lines_waiver_covers_module(self) -> None:
        waiver = '# topdown-ignore(CANON-01/fn-lines, reason="generated script for tests")\n'
        script = "".join(f"print({index})\n" for index in range(90))
        self.assertEqual(_band_keys(waiver + script, "pkg/gen.py"), [])
        self.assertEqual(_band_keys(script, "pkg/gen.py"), ["CANON-01/fn-lines"])


if __name__ == "__main__":
    unittest.main()
