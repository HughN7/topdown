"""CANON-02/io-call: I/O calls inside pure_dirs, matched by callee name after import aliases."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

import unittest

from topdown.core.lang_adapters import ADAPTERS

from ._oracle import check_source

IO_KEY = ("CANON-02", "io-call")
PURE_TOML = '[thresholds]\nrequire_tier_tags = false\n[boundaries]\npure_dirs = ["src/domain"]\n'
NO_PURE_TOML = "[thresholds]\nrequire_tier_tags = false\n"
# (path, source, expected (line, callee)) per language: one plain I/O call in a pure file.
PLAIN_CALLS: dict[str, tuple[str, str, list[tuple[int, str]]]] = {
    "python": ("src/domain/calc.py", "def load():\n    return open('data.txt')\n", [(2, "open")]),
    "typescript": (
        "src/domain/calc.ts",
        "export function load(): void {\n  fetch('x');\n}\n",
        [(2, "fetch")],
    ),
    "tsx": (
        "src/domain/calc.tsx",
        "export function load(): void {\n  console.log('x');\n}\n",
        [(2, "console.log")],
    ),
    "javascript": (
        "src/domain/calc.js",
        "export function load() {\n  return Math.random();\n}\n",
        [(2, "Math.random")],
    ),
    "swift": ("src/domain/calc.swift", 'func load() {\n    print("x")\n}\n', [(2, "print")]),
    "rust": ("src/domain/calc.rs", 'pub fn load() {\n    println!("x");\n}\n', [(2, "println")]),
    "go": (
        "src/domain/calc.go",
        'package domain\n\nimport "os"\n\nfunc Load() {\n\tos.Getenv("X")\n}\n',
        [(6, "os.Getenv")],
    ),
    "c": (
        "src/domain/calc.c",
        '#include <stdio.h>\n\nvoid load(void) {\n    printf("x");\n}\n',
        [(4, "printf")],
    ),
    "zig": (
        "src/domain/calc.zig",
        'pub fn load() void {\n    std.debug.print("x", .{});\n}\n',
        [(2, "std.debug.print")],
    ),
}


# [L0] (Line, Callee) For Each io-call Finding In One Snippet
def io_findings(source: str, path: str, toml: str = PURE_TOML) -> list[tuple[int, str]]:
    found = check_source(source, path, toml)
    return [
        (entry.line, entry.message.split("'")[1])
        for entry in found
        if (entry.rule, entry.category) == IO_KEY
    ]


class IoCallTests(unittest.TestCase):
    def test_fetch_in_pure_flagged(self) -> None:
        source = "export function load(): void {\n  fetch('https://example.test');\n}\n"
        found = check_source(source, "src/domain/calc.ts", PURE_TOML)
        io = [entry for entry in found if (entry.rule, entry.category) == IO_KEY]
        self.assertEqual([(entry.line, entry.level) for entry in io], [(2, "warn")])
        self.assertIn("pass the value or a callable in from the shell", io[0].message)
        self.assertIn("I/O call 'fetch' in pure module", io[0].message)

    def test_fetch_in_shell_ok(self) -> None:
        source = "export function load(): void {\n  fetch('https://example.test');\n}\n"
        self.assertEqual(io_findings(source, "src/shell/calc.ts"), [])

    def test_aliased_import_resolved(self) -> None:
        source = "from time import time as now\n\n\ndef tick():\n    return now()\n"
        self.assertEqual(io_findings(source, "src/domain/calc.py"), [(5, "time.time")])

    def test_no_pure_dirs_no_findings(self) -> None:
        source = "export function load(): void {\n  fetch('x');\n  return new Date();\n}\n"
        self.assertEqual(io_findings(source, "src/domain/calc.ts", NO_PURE_TOML), [])

    def test_new_date_no_args_flagged_with_args_ok(self) -> None:
        source = "export function stamp(): Date {\n  return new Date();\n}\nexport function fixed(): Date {\n  return new Date(0);\n}\n"
        self.assertEqual(io_findings(source, "src/domain/calc.ts"), [(2, "new Date")])

    def test_plain_call_flagged_in_every_language(self) -> None:
        for language, (path, source, expected) in PLAIN_CALLS.items():
            with self.subTest(language=language):
                self.assertEqual(io_findings(source, path), expected)

    def test_every_language_has_io_call_names(self) -> None:
        for language, adapter in ADAPTERS.items():
            with self.subTest(language=language):
                self.assertTrue(adapter.io_calls)

    def test_method_on_unknown_receiver_not_flagged(self) -> None:
        source = "def close(handle):\n    return handle.open()\n"
        self.assertEqual(io_findings(source, "src/domain/calc.py"), [])

    def test_rust_module_alias_resolved(self) -> None:
        source = 'use std::fs as files;\n\npub fn load() {\n    let _ = files::read("x");\n}\n'
        self.assertEqual(io_findings(source, "src/domain/calc.rs"), [(4, "std::fs::read")])

    def test_go_import_alias_resolved(self) -> None:
        source = 'package domain\n\nimport h "net/http"\n\nfunc Load() {\n\th.Get("u")\n}\n'
        self.assertEqual(io_findings(source, "src/domain/calc.go"), [(6, "http.Get")])

    def test_dynamic_imports_flagged(self) -> None:
        # Python dynamic imports are policed by CANON-02/io-import, not as io calls.
        python = "import importlib\n\n\ndef load(name):\n    return importlib.import_module(name) or __import__(name)\n"
        typescript = "export function load(name: string) {\n  return import(name);\n}\n"
        self.assertEqual(io_findings(python, "src/domain/calc.py"), [])
        self.assertEqual(io_findings(typescript, "src/domain/calc.ts"), [(2, "import")])

    def test_chained_method_reports_once_naming_io_function(self) -> None:
        rust = 'use std::fs;\npub fn h() -> String {\n    fs::read_to_string("a").unwrap()\n}\n'
        python = "import random\n\n\ndef pick(xs):\n    return random.choice(xs).upper()\n"
        swift = "func f(u: URL) {\n    URLSession.shared.dataTask(with: u).resume()\n}\n"
        self.assertEqual(io_findings(rust, "src/domain/a.rs"), [(3, "std::fs::read_to_string")])
        self.assertEqual(io_findings(python, "src/domain/a.py"), [(5, "random.choice")])
        self.assertEqual(
            io_findings(swift, "src/domain/a.swift"), [(2, "URLSession.shared.dataTask")]
        )

    def test_swift_date_with_arguments_pure_clock_reads_flagged(self) -> None:
        source = (
            "func f(ts: Double) -> Date {\n    Date(timeIntervalSince1970: ts)\n}\n"
            "func g() -> Date {\n    Date()\n}\nfunc h() -> Date {\n    Date.now\n}\n"
        )
        self.assertEqual(io_findings(source, "src/domain/a.swift"), [(5, "Date"), (8, "Date.now")])

    def test_rust_qualified_clock_and_print_macros_flagged(self) -> None:
        source = (
            'pub fn a() {\n    let _ = std::time::Instant::now();\n    print!("x");\n'
            '    dbg!(1);\n    eprintln!("y");\n}\n'
        )
        self.assertEqual(
            [name for _, name in io_findings(source, "src/domain/a.rs")],
            ["std::time::Instant::now", "print", "dbg", "eprintln"],
        )

    def test_waiver_with_reason_suppresses(self) -> None:
        source = 'def load():\n    # topdown-ignore(CANON-02/io-call, reason="adapter boundary for tests")\n    return open("x")\n'
        self.assertEqual(io_findings(source, "src/domain/calc.py"), [])


if __name__ == "__main__":
    unittest.main()
