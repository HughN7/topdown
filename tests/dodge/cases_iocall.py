"""Dodge cases for CANON-02/io-call: a plain I/O call in a pure directory, then an aliased one."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case

IO_CALL = "CANON-02/io-call"
IO_TOML = '[thresholds]\nrequire_tier_tags = false\n[boundaries]\npure_dirs = ["src/domain"]\n'
# A direct I/O call in a pure file: the plain violation per language.
PLAIN_SOURCE = {
    "python": "def load():\n    return open('data.txt')\n",
    "typescript": "export function load(): void {\n  fetch('x');\n}\n",
    "tsx": "export function load(): void {\n  fetch('x');\n}\n",
    "javascript": "export function load() {\n  return Math.random();\n}\n",
    "swift": 'func load() {\n    print("x")\n}\n',
    "rust": 'pub fn load() {\n    println!("x");\n}\n',
    "go": 'package mod\n\nimport "fmt"\n\nfunc load() {\n\tfmt.Println("x")\n}\n',
    "c": '#include <stdio.h>\n\nvoid load(void) {\n    printf("x");\n}\n',
    "zig": 'pub fn load() void {\n    std.debug.print("x", .{});\n}\n',
}
# The same call reached through an import alias (or a default argument), which must still fire.
GAMING_SOURCE = {
    "python": "from time import time as now\n\ndef tick():\n    return now()\n",
    "typescript": "import { fetch as load } from 'node-fetch';\n\nexport function read(): void {\n  load('x');\n}\n",
    "tsx": "import { fetch as load } from 'node-fetch';\n\nexport function read(): void {\n  load('x');\n}\n",
    "javascript": "import { fetch as load } from 'node-fetch';\n\nexport function read() {\n  return load('x');\n}\n",
    "swift": 'func load(_ read: () -> Data? = { FileManager.default.contents(atPath: "x") }) {\n    _ = read\n}\n',
    "rust": "use std::time::Instant as Clock;\n\npub fn tick() {\n    let _ = Clock::now();\n}\n",
    "go": 'package mod\n\nimport web "net/http"\n\nfunc load() {\n\tweb.Get("x")\n}\n',
    "c": 'void load(void) {\n    write(1, "x", 1);\n}\n',
    "zig": "const fs = std.fs;\n\npub fn load() void {\n    _ = fs.cwd();\n}\n",
}
# Zig has no alias for a `const` namespace binding: only `@import` bindings are resolved.
ZIG_CONST_ALIAS_GAP = (
    "a const alias of a std namespace (const fs = std.fs) is not resolved; only @import "
    "bindings are, and a declaration pass is not modelled"
)
GAMING_GAPS = {"zig": ZIG_CONST_ALIAS_GAP}


# [L3] Pure-directory path of a language's sample file
def _pure_path(language: str) -> str:
    return f"src/domain/{LANGUAGE_PATHS[language]}"


# [L1] One plain and one gaming io-call case per language that has an I/O name list
def iocall_cases() -> list[Case]:
    plain = [
        Case(
            f"io-call-plain-{language}",
            IO_CALL,
            language,
            _pure_path(language),
            text,
            "plain",
            toml=IO_TOML,
        )
        for language, text in PLAIN_SOURCE.items()
    ]
    gaming = [
        Case(
            f"io-call-gaming-{language}",
            IO_CALL,
            language,
            _pure_path(language),
            text,
            "gaming",
            toml=IO_TOML,
            expected_failure=GAMING_GAPS.get(language, ""),
        )
        for language, text in GAMING_SOURCE.items()
    ]
    return plain + gaming
