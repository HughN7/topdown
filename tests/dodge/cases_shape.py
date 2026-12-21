"""Dodge cases for CANON-05 (nesting, ternary) and CANON-01 (size, order, depth, tier tags)."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case

NESTING = "CANON-05/nesting-max"
TERNARY = "CANON-05/nested-ternary"
FN_LINES = "CANON-01/fn-lines"
BIG = 150
TYPE_FIELDS = 800
DEEP_BODIES = {
    "python": "def walk(rows, flag):\n    for row in rows:\n        if flag:\n            for cell in row:\n                if cell:\n                    print(cell)\n",
    "typescript": "export function walk(rows: number[][], flag: boolean): void {\n  for (const row of rows) {\n    if (flag) {\n      for (const cell of row) {\n        if (cell) {\n          console.log(cell);\n        }\n      }\n    }\n  }\n}\n",
    "javascript": "export function walk(rows, flag) {\n  for (const row of rows) {\n    if (flag) {\n      for (const cell of row) {\n        if (cell) {\n          console.log(cell);\n        }\n      }\n    }\n  }\n}\n",
    "swift": "func walk(rows: [[Int]], flag: Bool) {\n    for row in rows {\n        if flag {\n            for cell in row {\n                if cell > 0 {\n                    print(cell)\n                }\n            }\n        }\n    }\n}\n",
    "rust": 'pub fn walk(rows: &[Vec<i32>], flag: bool) {\n    for row in rows {\n        if flag {\n            for cell in row {\n                if *cell > 0 {\n                    println!("{}", cell);\n                }\n            }\n        }\n    }\n}\n',
    "go": "package mod\n\nfunc walk(rows [][]int, flag bool) {\n\tfor _, row := range rows {\n\t\tif flag {\n\t\t\tfor _, cell := range row {\n\t\t\t\tif cell > 0 {\n\t\t\t\t\tprintln(cell)\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n",
    "c": "void walk(int rows[][4], int count, int flag) {\n    for (int row = 0; row < count; row++) {\n        if (flag) {\n            for (int cell = 0; cell < 4; cell++) {\n                if (rows[row][cell]) {\n                    flag = 0;\n                }\n            }\n        }\n    }\n}\n",
    "zig": "pub fn walk(rows: []const []const i32, flag: bool) void {\n    for (rows) |row| {\n        if (flag) {\n            for (row) |cell| {\n                if (cell > 0) {\n                    return;\n                }\n            }\n        }\n    }\n}\n",
}


# [L0] CANON-05 nesting-max (plain per language, local-class method) and nested-ternary
def shape_cases() -> list[Case]:
    cases = [
        Case(f"nesting-plain-{language}", NESTING, language, LANGUAGE_PATHS[language], text)
        for language, text in DEEP_BODIES.items()
    ]
    method_lines = DEEP_BODIES["python"].replace(
        "def walk(rows, flag)", "def walk(self, rows, flag)"
    )
    indented = "\n".join("        " + line if line else line for line in method_lines.splitlines())
    local_class = "def outer(items):\n    class Worker:\n" + indented + "\n    return Worker()\n"
    cases.append(
        Case(
            "nesting-local-class-method-python", NESTING, "python", "mod.py", local_class, "gaming"
        )
    )
    return cases + ternary_cases()


# [L1] CANON-05/nested-ternary: nested, parenthesised and chained forms
def ternary_cases() -> list[Case]:
    arrow = "export const pick = (first: boolean, second: boolean, third: boolean) => ({expr});\n"
    swift = "func pick(first: Bool, second: Bool) -> Int {{\n    return {expr}\n}}\n"
    return [
        Case(
            "ternary-plain-python",
            TERNARY,
            "python",
            "mod.py",
            "def pick(first, second):\n    return (1 if second else 2) if first else 3\n",
        ),
        Case(
            "ternary-chain-python",
            TERNARY,
            "python",
            "mod.py",
            "def pick(first, second, third):\n    return 1 if first else 2 if second else 3 if third else 4\n",
            "gaming",
        ),
        Case(
            "ternary-plain-typescript",
            TERNARY,
            "typescript",
            "mod.ts",
            arrow.format(expr="first ? (second ? 1 : 2) : 3"),
        ),
        Case(
            "ternary-paren-typescript",
            TERNARY,
            "typescript",
            "mod.ts",
            arrow.format(expr="first ? (second ? 1 : 2) : 3"),
            "gaming",
        ),
        Case(
            "ternary-chain-typescript",
            TERNARY,
            "typescript",
            "mod.ts",
            arrow.format(expr="first ? 1 : second ? 2 : third ? 3 : 4"),
            "gaming",
        ),
        Case(
            "ternary-plain-javascript",
            TERNARY,
            "javascript",
            "mod.js",
            "export const pick = (first, second) => (first ? (second ? 1 : 2) : 3);\n",
        ),
        Case(
            "ternary-plain-swift",
            TERNARY,
            "swift",
            "mod.swift",
            swift.format(expr="first ? second ? 1 : 2 : 3"),
        ),
        Case(
            "ternary-tuple-paren-swift",
            TERNARY,
            "swift",
            "mod.swift",
            swift.format(expr="first ? (second ? 1 : 2) : 3"),
            "gaming",
        ),
        Case(
            "ternary-condition-paren-swift",
            TERNARY,
            "swift",
            "mod.swift",
            swift.format(expr="(first ? true : false) ? 1 : 2"),
            "gaming",
        ),
        Case(
            "ternary-plain-c",
            TERNARY,
            "c",
            "mod.c",
            "int pick(int first, int second) {\n    return first ? second ? 1 : 2 : 3;\n}\n",
        ),
    ]


# [L0] CANON-01 fn-lines, type-lines, order, call-depth and tier-tag
def size_and_order_cases() -> list[Case]:
    return [*fn_line_cases(), *type_cases(), *order_cases(), *depth_and_tag_cases()]


# [L1] CANON-01/fn-lines: a 150-statement body per language, plus semicolon packing
def fn_line_cases() -> list[Case]:
    statements = {
        "python": ("def big():\n", "    total{n} = {n}\n", ""),
        "typescript": (
            "export function big(): void {{\n".replace("{{", "{"),
            "  const total{n} = {n};\n",
            "}\n",
        ),
        "javascript": ("export function big() {\n", "  const total{n} = {n};\n", "}\n"),
        "swift": ("func big() {\n", "    let total{n} = {n}\n", "}\n"),
        "rust": ("pub fn big() {\n", "    let total{n} = {n};\n", "}\n"),
        "go": ("package mod\n\nfunc big() {\n", "\ttotal{n} := {n}\n", "}\n"),
        "c": ("void big(void) {\n", "    int total{n} = {n};\n", "}\n"),
        "zig": ("pub fn big() void {\n", "    const total{n}: i32 = {n};\n", "}\n"),
    }
    cases = [
        Case(
            f"fn-lines-plain-{language}",
            FN_LINES,
            language,
            LANGUAGE_PATHS[language],
            head + "".join(line.format(n=count) for count in range(BIG)) + tail,
        )
        for language, (head, line, tail) in statements.items()
    ]
    packed = "def big():\n" + "".join(f"    total{n} = {n}; other{n} = {n}\n" for n in range(BIG))
    return cases + [
        Case("fn-lines-semicolon-packing-python", FN_LINES, "python", "mod.py", packed, "gaming")
    ]


# [L1] CANON-01/type-lines: one big type, and one split across extensions
def type_cases() -> list[Case]:
    key = "CANON-01/type-lines"
    count = range(TYPE_FIELDS)
    split = "struct Big {}\nextension Big { func go() -> Int { return 1 } }\n" + "".join(
        "extension Big {\n"
        + "".join(f"    var field{part}x{n}: Int {{ {n} }}\n" for n in range(40))
        + "}\n"
        for part in range(20)
    )
    return [
        Case(
            "type-lines-plain-python",
            key,
            "python",
            "mod.py",
            "class Big:\n    def go(self):\n        return 1\n"
            + "".join(f"    field{n} = {n}\n" for n in count),
        ),
        Case(
            "type-lines-plain-typescript",
            key,
            "typescript",
            "mod.ts",
            "export class Big {\n  go(): number { return 1; }\n"
            + "".join(f"  field{n} = {n};\n" for n in count)
            + "}\n",
        ),
        Case(
            "type-lines-plain-swift",
            key,
            "swift",
            "mod.swift",
            "struct Big {\n    func go() -> Int { return 1 }\n"
            + "".join(f"    var field{n} = {n}\n" for n in count)
            + "}\n",
        ),
        Case(
            "type-lines-plain-rust",
            key,
            "rust",
            "mod.rs",
            "pub struct Big;\nimpl Big {\n    pub fn go() -> i32 { 1 }\n"
            + "".join(f"    pub const FIELD{n}: i32 = {n};\n" for n in count)
            + "}\n",
        ),
        Case("type-lines-split-extensions-swift", key, "swift", "mod.swift", split, "gaming"),
    ]


# [L1] CANON-01/order: a function calling a callee defined above it
def order_cases() -> list[Case]:
    order = {
        "python": "def helper():\n    return 1\n\ndef main():\n    return helper()\n",
        "typescript": "export function helper(): number {\n  return 1;\n}\n\nexport function main(): number {\n  return helper();\n}\n",
        "javascript": "export function helper() {\n  return 1;\n}\n\nexport function main() {\n  return helper();\n}\n",
        "swift": "func helper() -> Int {\n    return 1\n}\n\nfunc main() -> Int {\n    return helper()\n}\n",
        "rust": "fn helper() -> i32 {\n    1\n}\n\npub fn run() -> i32 {\n    helper()\n}\n",
        "go": "package mod\n\nfunc helper() int {\n\treturn 1\n}\n\nfunc Run() int {\n\treturn helper()\n}\n",
        "c": "int helper(void) {\n    return 1;\n}\n\nint run(void) {\n    return helper();\n}\n",
        "zig": "fn helper() i32 {\n    return 1;\n}\n\npub fn run() i32 {\n    return helper();\n}\n",
    }
    cases = [
        Case(f"order-plain-{language}", "CANON-01/order", language, LANGUAGE_PATHS[language], text)
        for language, text in order.items()
    ]
    alias = "def helper():\n    return 1\n\nalias = helper\n\ndef main():\n    return helper()\n"
    return cases + [
        Case(
            "order-callee-with-alias-python", "CANON-01/order", "python", "mod.py", alias, "gaming"
        )
    ]


# [L1] CANON-01 call-depth chains and tier-tag omissions (tier tags on)
def depth_and_tag_cases() -> list[Case]:
    depth = "CANON-01/call-depth"
    python_chain = (
        "".join(
            f"def level{n}():\n    step = {n}\n    return level{n + 1}() + step\n\n"
            for n in range(5)
        )
        + "def level5():\n    first = 1\n    second = 2\n    third = 3\n    return first + second + third\n"
    )
    ts_chain = (
        "".join(
            f"export function level{n}(): number {{\n  const step = {n};\n  return level{n + 1}() + step;\n}}\n\n"
            for n in range(5)
        )
        + "export function level5(): number {\n  const first = 1;\n  const second = 2;\n  const third = 3;\n  return first + second + third;\n}\n"
    )
    entry_outside_outer = {
        "python": (
            "def main():\n    return run()\n\n"
            "# [entry] Run\ndef run():\n    return step()\n\n"
            "def step():\n    return 1\n"
        ),
        "typescript": (
            "export function main(): number {\n  return run();\n}\n\n"
            "// [entry] Run\nfunction run(): number {\n  return step();\n}\n\n"
            "function step(): number {\n  return 1;\n}\n"
        ),
        "swift": (
            "func main() -> Int {\n    return run()\n}\n\n"
            "// [entry] Run\nfunc run() -> Int {\n    return step()\n}\n\n"
            "func step() -> Int {\n    return 1\n}\n"
        ),
        "rust": (
            "pub fn main_fn() -> i32 {\n    run()\n}\n\n"
            "// [entry] Run\nfn run() -> i32 {\n    step()\n}\n\n"
            "fn step() -> i32 {\n    1\n}\n"
        ),
        "go": (
            "package mod\n\nfunc Main() int {\n\treturn run()\n}\n\n"
            "// [entry] Run\nfunc run() int {\n\treturn step()\n}\n\n"
            "func step() int {\n\treturn 1\n}\n"
        ),
    }
    cases = [
        Case(
            f"tier-tag-outside-outer-{language}",
            "CANON-01/tier-tag",
            language,
            LANGUAGE_PATHS[language],
            text,
            toml=None,
        )
        for language, text in entry_outside_outer.items()
    ]
    return cases + [
        Case("call-depth-plain-python", depth, "python", "mod.py", python_chain),
        Case("call-depth-chain-typescript", depth, "typescript", "mod.ts", ts_chain, "gaming"),
        Case(
            "tier-tag-deep-python",
            "CANON-01/tier-tag",
            "python",
            "mod.py",
            "# [entry] Top\ndef top():\n    return mid()\n\n"
            "def mid():\n    return run()\n\n"
            "# [entry] Run\ndef run():\n    return 1\n",
            "gaming",
            toml=None,
        ),
        Case(
            "tier-tag-entry-under-untagged-typescript",
            "CANON-01/tier-tag",
            "typescript",
            "mod.ts",
            "export function start(): boolean {\n  return connect();\n}\n\n"
            "// [entry] Connect\nfunction connect(): boolean {\n  return ready();\n}\n\n"
            "function ready(): boolean {\n  return true;\n}\n",
            "gaming",
            toml=None,
        ),
    ]
