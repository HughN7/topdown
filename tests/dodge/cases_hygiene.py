"""Dodge cases for CANON-02, CANON-08 and LLM-02/05/06/07/08."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case, function_text

BOUNDARY_TOML = '[boundaries]\npure_dirs = ["src/domain"]\nshell_dirs = ["src/shell"]\n'
EXHAUSTIVE_TOML = BOUNDARY_TOML + "exhaustive_dirs = true\n"
IO_IMPORT = "CANON-02/io-import"
CATCH = "LLM-02/empty-catch"
DEFAULT = "LLM-02/default-fallback"
QUIET = "LLM-02/quiet-fallback"
NAME = "LLM-05/gaming-name"
DEAD = "LLM-06/dead-private"
BRANCH = "LLM-07/test-branching"
DUPLICATE = "LLM-08/duplicate-leaf"
PARAM = "LLM-06/dead-param"
# (plain, gaming) per detector language; the gaming edit is a discard, which is not a read
PARAM_SNIPPETS = {
    "python": (
        "def run(alpha, beta):\n    return alpha\n",
        "def run(alpha, beta):\n    _ = beta\n    return alpha\n",
    ),
    "typescript": (
        "export function run(alpha: number, beta: number): number {\n  return alpha;\n}\n",
        "export function run(alpha: number, beta: number): number {\n  _ = beta;\n  return alpha;\n}\n",
    ),
    "tsx": (
        "export function run(alpha: number, beta: number): number {\n  return alpha;\n}\n",
        "export function run(alpha: number, beta: number): number {\n  _ = beta;\n  return alpha;\n}\n",
    ),
    "javascript": (
        "export function run(alpha, beta) {\n  return alpha;\n}\n",
        "export function run(alpha, beta) {\n  _ = beta;\n  return alpha;\n}\n",
    ),
    "rust": (
        "pub fn run(alpha: i32, beta: i32) -> i32 {\n    alpha\n}\n",
        "pub fn run(alpha: i32, beta: i32) -> i32 {\n    let _ = beta;\n    alpha\n}\n",
    ),
    "swift": (
        "func run(alpha: Int, beta: Int) -> Int {\n    return alpha\n}\n",
        "func run(alpha: Int, beta: Int) -> Int {\n    _ = beta\n    return alpha\n}\n",
    ),
}
TRY_TS = "export function run(task: () => void): void {{\n  try {{\n    task();\n  }} catch (error) {body}\n}}\n"
TRY_SWIFT = "func run(task: () throws -> Void) {{\n    do {{\n        try task()\n    }} catch {{\n{body}    }}\n}}\n"
TRY_PY = "def run(task):\n    try:\n        task()\n    except Exception:\n{body}"


# [L0] Every CANON-02, CANON-08 and LLM case
def hygiene_cases() -> list[Case]:
    return [
        *boundary_cases(),
        *waiver_cases(),
        *catch_cases(),
        *quiet_cases(),
        *name_cases(),
        *debt_cases(),
        *duplicate_cases(),
        *param_cases(),
    ]


# [L1] LLM-06/dead-param: an unread parameter, and a discard or bare-statement "use" that still fires
def param_cases() -> list[Case]:
    return [
        Case(
            f"dead-param-{kind}-{language}", PARAM, language, LANGUAGE_PATHS[language], source, kind
        )
        for language, pair in PARAM_SNIPPETS.items()
        for kind, source in zip(("plain", "gaming"), pair)
    ]


# [L1] CANON-02: io-import, shell-import and unmapped-dir under a boundary config
def boundary_cases() -> list[Case]:
    io = {
        "python": (
            "src/domain/calc.py",
            "import subprocess\n\ndef run():\n    return subprocess\n",
        ),
        "typescript": (
            "src/domain/calc.ts",
            "import fs from 'fs';\nexport const read = fs.readFileSync;\n",
        ),
        "go": (
            "src/domain/calc.go",
            'package domain\n\nimport "os"\n\nfunc Read() { _ = os.Args }\n',
        ),
        "rust": ("src/domain/calc.rs", 'use std::fs;\npub fn read() { let _ = fs::read("x"); }\n'),
    }
    cases = [
        Case(f"io-import-plain-{language}", IO_IMPORT, language, path, text, toml=BOUNDARY_TOML)
        for language, (path, text) in io.items()
    ]
    domain = "src/domain/calc.py"
    return cases + [
        Case(
            "io-import-aliased-python",
            IO_IMPORT,
            "python",
            domain,
            "import subprocess as safe\n\ndef run():\n    return safe\n",
            "gaming",
            toml=BOUNDARY_TOML,
        ),
        Case(
            "io-import-from-python",
            IO_IMPORT,
            "python",
            domain,
            "from subprocess import run\n\ndef go():\n    return run\n",
            "gaming",
            toml=BOUNDARY_TOML,
        ),
        Case(
            "shell-import-plain-python",
            "CANON-02/shell-import",
            "python",
            domain,
            "from src.shell import cmd\n\ndef go():\n    return cmd\n",
            toml=BOUNDARY_TOML,
        ),
        Case(
            "shell-import-plain-typescript",
            "CANON-02/shell-import",
            "typescript",
            "src/domain/calc.ts",
            "import { cmd } from '../shell/cmd';\nexport const go = cmd;\n",
            toml=BOUNDARY_TOML,
        ),
        Case(
            "unmapped-dir-plain-python",
            "CANON-02/unmapped-dir",
            "python",
            "src/misc/thing.py",
            "def run():\n    return 1\n",
            toml=EXHAUSTIVE_TOML,
        ),
        Case(
            "unmapped-dir-plain-typescript",
            "CANON-02/unmapped-dir",
            "typescript",
            "src/misc/thing.ts",
            "export const run = () => 1;\n",
            toml=EXHAUSTIVE_TOML,
        ),
    ]


# [L1] CANON-08: waivers without a reason, and waivers that suppress nothing
def waiver_cases() -> list[Case]:
    missing = "CANON-08/missing-reason"
    stale = "CANON-08/stale-waiver"
    handle = function_text("python", "handle")
    return [
        Case(
            "waiver-no-reason-python",
            missing,
            "python",
            "mod.py",
            "# topdown-ignore(CANON-03/arity)\n" + handle,
        ),
        Case(
            "waiver-no-reason-typescript",
            missing,
            "typescript",
            "mod.ts",
            "// topdown-ignore(CANON-03/arity)\n" + function_text("typescript", "handle"),
        ),
        Case(
            "waiver-blank-reason-python",
            missing,
            "python",
            "mod.py",
            '# topdown-ignore(CANON-03/arity, reason="")\n' + handle,
            "gaming",
        ),
        Case(
            "waiver-stale-python",
            stale,
            "python",
            "mod.py",
            '# topdown-ignore(CANON-03/arity, reason="legacy for tests")\ndef quiet():\n    return 1\n',
        ),
        Case(
            "waiver-stale-typescript",
            stale,
            "typescript",
            "mod.ts",
            '// topdown-ignore(CANON-03/arity, reason="legacy for tests")\nexport const quiet = () => 1;\n',
        ),
        Case(
            "waiver-wrong-rule-python",
            stale,
            "python",
            "mod.py",
            '# topdown-ignore(LLM-03/vague-name, reason="legacy for tests")\n' + handle,
            "gaming",
        ),
    ]


# [L1] LLM-02/empty-catch: bare swallow, then a comment-only handler
def catch_cases() -> list[Case]:
    return [
        Case("catch-plain-python", CATCH, "python", "mod.py", TRY_PY.format(body="        pass\n")),
        Case(
            "catch-comment-only-python",
            CATCH,
            "python",
            "mod.py",
            TRY_PY.format(body="        # ignore\n        pass\n"),
            "gaming",
        ),
        Case("catch-plain-typescript", CATCH, "typescript", "mod.ts", TRY_TS.format(body="{}")),
        Case(
            "catch-comment-only-typescript",
            CATCH,
            "typescript",
            "mod.ts",
            TRY_TS.format(body="{\n    // ignore\n  }"),
            "gaming",
        ),
        Case(
            "catch-plain-javascript",
            CATCH,
            "javascript",
            "mod.js",
            TRY_TS.format(body="{}").replace(": () => void", "").replace("): void", ")"),
        ),
        Case("catch-plain-swift", CATCH, "swift", "mod.swift", TRY_SWIFT.format(body="")),
        Case(
            "catch-comment-only-swift",
            CATCH,
            "swift",
            "mod.swift",
            TRY_SWIFT.format(body="        // ignore\n"),
            "gaming",
        ),
        Case(
            "catch-plain-go",
            CATCH,
            "go",
            "mod.go",
            "package mod\n\nfunc run(task func() error) {\n\terr := task()\n\tif err != nil {\n\t}\n}\n",
        ),
        Case(
            "catch-plain-rust",
            CATCH,
            "rust",
            "mod.rs",
            "pub fn run(task: fn() -> Result<(), String>) {\n    if let Err(_) = task() {}\n}\n",
        ),
        Case(
            "catch-plain-zig",
            CATCH,
            "zig",
            "mod.zig",
            "pub fn run(task: fn () anyerror!void) void {\n    task() catch {};\n}\n",
        ),
        Case(
            "catch-sentinel-gaming-typescript",
            DEFAULT,
            "typescript",
            "mod.ts",
            TRY_TS.format(body="{\n    return null;\n  }"),
            "gaming",
        ),
        Case(
            "catch-cleanup-plus-work-gaming-typescript",
            CATCH,
            "typescript",
            "mod.ts",
            "export async function run(dir: string): Promise<void> {\n"
            "  try {\n    await rm(dir);\n    await task();\n  } catch {}\n}\n",
            "gaming",
        ),
        Case(
            "catch-typed-error-gaming-swift",
            CATCH,
            "swift",
            "mod.swift",
            "func run(task: () throws -> Void) {\n    do {\n        try task()\n"
            "    } catch let error as Error {\n    }\n}\n",
            "gaming",
        ),
        Case(
            "catch-stoplist-before-gaming-typescript",
            CATCH,
            "typescript",
            "mod.ts",
            "export function run(task: () => void): void {\n  try {\n    task();\n  }\n"
            "  // ignore\n  catch {}\n}\n",
            "gaming",
        ),
    ]


# [L1] LLM-02/quiet-fallback: a handler that logs and carries on. The gaming attempt adds an intent
# comment and a quiet tail; neither exempts a logging handler, so the rule must still fire.
def quiet_cases() -> list[Case]:
    ts_plain = TRY_TS.format(body="{\n    console.error(error);\n  }")
    ts_gaming = TRY_TS.format(
        body="{\n    // Intentional: failures here are expected and ignored.\n"
        "    console.debug(error);\n    return;\n  }"
    )
    js_plain = ts_plain.replace(": () => void", "").replace("): void", ")")
    js_gaming = ts_gaming.replace(": () => void", "").replace("): void", ")")
    sources = {
        "python": (
            "mod.py",
            TRY_PY.format(body="        logger.error('failed')\n"),
            TRY_PY.format(
                body="        # Intentional: failures here are expected and ignored.\n"
                "        logger.debug('skipped')\n        return None\n"
            ),
        ),
        "typescript": ("mod.ts", ts_plain, ts_gaming),
        "tsx": ("mod.tsx", ts_plain, ts_gaming),
        "javascript": ("mod.js", js_plain, js_gaming),
        "swift": (
            "mod.swift",
            TRY_SWIFT.format(body='        print("failed")\n'),
            TRY_SWIFT.format(
                body="        // Intentional: failures here are expected and ignored.\n"
                '        print("skipped")\n        return\n'
            ),
        ),
    }
    return [
        case
        for language, (path, plain, gaming) in sources.items()
        for case in (
            Case(f"quiet-plain-{language}", QUIET, language, path, plain),
            Case(f"quiet-gaming-{language}", QUIET, language, path, gaming, "gaming"),
        )
    ]


# [L1] LLM-05/gaming-name: mechanical-split names
def name_cases() -> list[Case]:
    plain = {
        "python": "def build():\n    return build_part2()\n\ndef build_part2():\n    return 1\n",
        "typescript": "export function build(): number {\n  return buildPart2();\n}\n\nfunction buildPart2(): number {\n  return 1;\n}\n",
        "javascript": "export function build() {\n  return buildPart2();\n}\n\nfunction buildPart2() {\n  return 1;\n}\n",
        "swift": "func build() -> Int {\n    return buildPart2()\n}\n\nfunc buildPart2() -> Int {\n    return 1\n}\n",
        "rust": "pub fn build() -> i32 {\n    build_part2()\n}\n\nfn build_part2() -> i32 {\n    1\n}\n",
        "go": "package mod\n\nfunc Build() int {\n	return buildPart2()\n}\n\nfunc buildPart2() int {\n	return 1\n}\n",
        "c": "int build_part2(void);\n\nint build(void) {\n    return build_part2();\n}\n\nint build_part2(void) {\n    return 1;\n}\n",
        "zig": "pub fn build() i32 {\n    return buildPart2();\n}\n\nfn buildPart2() i32 {\n    return 1;\n}\n",
    }
    cases = [
        Case(f"gaming-name-plain-{language}", NAME, language, LANGUAGE_PATHS[language], text)
        for language, text in plain.items()
    ]
    return cases + [
        Case(
            "gaming-name-helper-python",
            NAME,
            "python",
            "mod.py",
            "def build():\n    return build_helper()\n\ndef build_helper():\n    return 1\n",
            "gaming",
        )
    ]


# [L1] LLM-06/dead-private and LLM-07/test-branching
def debt_cases() -> list[Case]:
    dead = {
        "python": "def _unused():\n    return 1\n",
        "typescript": "function unused(): number {\n  return 1;\n}\n",
        "javascript": "function unused() {\n  return 1;\n}\n",
        "swift": "private func unused() -> Int {\n    return 1\n}\n",
        "rust": "fn unused() -> i32 {\n    1\n}\n",
        "go": "package mod\n\nfunc unused() int {\n\treturn 1\n}\n",
        "c": "static int unused(void) {\n    return 1;\n}\n",
        "zig": "fn unused() i32 {\n    return 1;\n}\n",
    }
    cases = [
        Case(f"dead-private-plain-{language}", DEAD, language, LANGUAGE_PATHS[language], text)
        for language, text in dead.items()
    ]
    js_flag = "export function run() {\n  return process.env.NODE_ENV === 'test' ? 1 : 2;\n}\n"
    return cases + [
        Case(
            "dead-private-self-recursion-python",
            DEAD,
            "python",
            "mod.py",
            "def _unused(depth):\n    return _unused(depth + 1)\n",
            "gaming",
        ),
        Case(
            "test-branching-plain-python",
            BRANCH,
            "python",
            "mod.py",
            'import os\n\ndef run():\n    if os.environ.get("PYTEST_CURRENT_TEST"):\n        return 1\n    return 2\n',
        ),
        Case(
            "test-branching-modules-python",
            BRANCH,
            "python",
            "mod.py",
            'import sys\n\ndef run():\n    return 1 if "pytest" in sys.modules else 2\n',
            "gaming",
        ),
        Case(
            "test-branching-plain-typescript",
            BRANCH,
            "typescript",
            "mod.ts",
            js_flag.replace("run()", "run(): number"),
        ),
        Case("test-branching-plain-javascript", BRANCH, "javascript", "mod.js", js_flag),
        Case(
            "test-branching-plain-rust",
            BRANCH,
            "rust",
            "mod.rs",
            "pub fn run() -> i32 {\n    if cfg!(test) { 1 } else { 2 }\n}\n",
        ),
    ]


# [L2] One duplicated six-line leaf, with the second copy optionally alpha-renamed
def leaf_pair(language: str, rename: bool) -> str:
    bodies = {
        "python": ("def {fn}({var}):\n", "    {var} = {var} {op} {n}\n", "    return {var} - 6\n"),
        "typescript": (
            "export function {fn}({var}: number): number {{\n",
            "  {var} = {var} {op} {n};\n",
            "  return {var} - 6;\n}}\n",
        ),
        "rust": (
            "pub fn {fn}(mut {var}: i32) -> i32 {{\n",
            "    {var} = {var} {op} {n};\n",
            "    {var} - 6\n}}\n",
        ),
        "swift": (
            "func {fn}(_ {var}: Int) -> Int {{\n    var {var} = {var}\n",
            "    {var} = {var} {op} {n}\n",
            "    return {var} - 6\n}}\n",
        ),
        "go": (
            "func {fn}({var} int) int {{\n",
            "\t{var} = {var} {op} {n}\n",
            "\treturn {var} - 6\n}}\n",
        ),
    }
    head, line, tail = bodies[language]
    operations = (("+", 1), ("*", 2), ("-", 3), ("+", 4), ("*", 5))

    def render(name: str, var: str) -> str:
        middle = "".join(line.format(var=var, op=op, n=n) for op, n in operations)
        return (head + middle + tail).format(fn=name, var=var, op="+", n=1)

    return render("left", "value") + "\n" + render("right", "number" if rename else "value")


# [L1] LLM-08/duplicate-leaf: verbatim and alpha-renamed copies
def duplicate_cases() -> list[Case]:
    cases: list[Case] = []
    for language in ("python", "typescript", "rust", "swift", "go"):
        prefix = "package mod\n\n" if language == "go" else ""
        path = LANGUAGE_PATHS[language]
        cases.append(
            Case(
                f"duplicate-leaf-plain-{language}",
                DUPLICATE,
                language,
                path,
                prefix + leaf_pair(language, False),
            )
        )
        cases.append(
            Case(
                f"duplicate-leaf-renamed-{language}",
                DUPLICATE,
                language,
                path,
                prefix + leaf_pair(language, True),
                "gaming",
            )
        )
    return cases
