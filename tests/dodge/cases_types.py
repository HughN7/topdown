"""Dodge cases for CANON-03: arity, escape-bag, tuple-width and type-laundering."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case, function_text, with_header

ARITY = "CANON-03/arity"
ESCAPE = "CANON-03/escape-bag"
FAMILY_NAMES = ("one", "two", "three")
PYTHON_ANY = "from typing import Any\n\n"
SWIFT_UNKNOWN_PROTOCOL = "struct Store {}\nextension Store: OrderLoading {\n"


CALLBACK_TAILS = {
    "python": ("register(handle)\n", 'HANDLERS = {"report": handle}\n'),
    "javascript": ("register(handle);\n", "export const HANDLERS = { report: handle };\n"),
    "typescript": ("register(handle);\n", "export const HANDLERS = { report: handle };\n"),
    "tsx": ("register(handle);\n", "export const HANDLERS = { report: handle };\n"),
    "swift": ("register(handle)\n", "let handlers = [handle]\n"),
    "rust": (
        "pub fn run() {\n    register(handle);\n}\n",
        "pub fn table() -> [fn(i32, i32, i32, i32, i32, i32, i32) -> i32; 1] {\n    [handle]\n}\n",
    ),
    "go": (
        "func run() {\n\tregister(handle)\n}\n",
        "var handlers = []func(int, int, int, int, int, int, int) int{handle}\n",
    ),
    "c": (
        "void run(void) { reg(handle); }\n",
        "int (*handlers[])(int, int, int, int, int, int, int) = { handle };\n",
    ),
    "zig": (
        "pub fn run() void {\n    register(&handle);\n}\n",
        "const handlers = .{ .report = handle };\n",
    ),
}


# [L0] CANON-03/arity: a plain violation per language, then gaming edits
def arity_cases() -> list[Case]:
    cases = [
        Case(
            f"arity-plain-{language}",
            ARITY,
            language,
            path,
            with_header(language, function_text(language, "handle")),
        )
        for language, path in LANGUAGE_PATHS.items()
    ]
    for language in ("python", "typescript", "javascript", "rust", "swift", "go"):
        body = "\n".join(function_text(language, name) for name in FAMILY_NAMES)
        cases.append(
            Case(
                f"arity-three-same-signature-{language}",
                ARITY,
                language,
                LANGUAGE_PATHS[language],
                with_header(language, body),
                "gaming",
            )
        )
    return cases + arity_gaming_cases() + arity_callback_cases()


# [L1] Arity dodges: fake callback, shadowing name, unknown protocol, widened override
def arity_gaming_cases() -> list[Case]:
    python_handle = function_text("python", "handle")
    typescript_handle = function_text("typescript", "handle")
    indented_swift = function_text("swift", "load").replace("\n", "\n    ").rstrip()
    widened = "def run(self, " + ", ".join(("alpha", "beta", "gamma", "delta", "epsilon", "zeta"))
    return [
        Case(
            "arity-fake-callback-python",
            ARITY,
            "python",
            "mod.py",
            python_handle + "_keep = handle\n",
            "gaming",
        ),
        Case(
            "arity-fake-callback-typescript",
            ARITY,
            "typescript",
            "mod.ts",
            typescript_handle + "const keep = handle;\n",
            "gaming",
        ),
        Case(
            "arity-same-named-parameter-python",
            ARITY,
            "python",
            "mod.py",
            python_handle + "\ndef other(handle):\n    print(handle)\n",
            "gaming",
        ),
        Case(
            "arity-unknown-protocol-swift",
            ARITY,
            "swift",
            "mod.swift",
            SWIFT_UNKNOWN_PROTOCOL + "    " + indented_swift + "\n}\n",
            "gaming",
        ),
        Case(
            "arity-unknown-interface-typescript",
            ARITY,
            "typescript",
            "mod.ts",
            "import { Loader } from './loader';\nexport class Store implements Loader {\n  "
            + typescript_handle.replace("export function ", "").replace("\n", "\n  ").rstrip()
            + "\n}\n",
            "gaming",
        ),
        Case(
            "arity-widened-override-python",
            ARITY,
            "python",
            "mod.py",
            "class _Base:\n    def run(self):\n        raise NotImplementedError\n\n"
            "class Job(_Base):\n    " + widened + "):\n        return alpha\n",
            "gaming",
        ),
        Case(
            "arity-framework-lookalike-swift",
            ARITY,
            "swift",
            "mod.swift",
            "class AppRouter: UIRouterBase {\n    " + indented_swift + "\n}\n",
            "gaming",
        ),
    ]


# [L0] CANON-03/escape-bag: plain per typed language, then gaming edits
def escape_cases() -> list[Case]:
    bag = {
        "python": PYTHON_ANY + "def load(payload: Any) -> dict[str, Any]:\n    return {}\n",
        "typescript": "export function load(payload: any): number {\n  return 1;\n}\n",
        "tsx": "export function load(payload: any): number {\n  return 1;\n}\n",
        "swift": "func load(payload: [String: Any]) -> Int {\n    return 1\n}\n",
        "rust": "use std::any::Any;\npub fn load(payload: Box<dyn Any>) -> i32 {\n    1\n}\n",
        "go": "package mod\n\nfunc load(payload interface{}) int {\n\treturn 1\n}\n",
    }
    cases = [
        Case(f"escape-plain-{language}", ESCAPE, language, LANGUAGE_PATHS[language], text)
        for language, text in bag.items()
    ]
    typed_family = (
        "export function {name}(alpha: any, beta: number): number {{\n  return beta;\n}}\n"
    )
    python_family = "def {name}(alpha: Any, beta: int) -> int:\n    return beta\n"
    return cases + [
        Case(
            "escape-array-any-typescript",
            ESCAPE,
            "typescript",
            "mod.ts",
            "export function load(rows: Array<any>): number {\n  return rows.length;\n}\n",
            "gaming",
        ),
        Case(
            "escape-bare-any-swift",
            ESCAPE,
            "swift",
            "mod.swift",
            "func load(payload: Any) -> Int {\n    return 1\n}\n",
            "gaming",
        ),
        Case(
            "escape-three-same-signature-typescript",
            ESCAPE,
            "typescript",
            "mod.ts",
            "\n".join(typed_family.format(name=name) for name in FAMILY_NAMES),
            "gaming",
        ),
        Case(
            "escape-three-same-signature-python",
            ESCAPE,
            "python",
            "mod.py",
            PYTHON_ANY + "\n".join(python_family.format(name=name) for name in FAMILY_NAMES),
            "gaming",
        ),
        Case(
            "escape-fake-callback-python",
            ESCAPE,
            "python",
            "mod.py",
            PYTHON_ANY + "def load(payload: Any) -> int:\n    return 1\n\n_keep = load\n",
            "gaming",
        ),
        Case(
            "escape-unknown-protocol-swift",
            ESCAPE,
            "swift",
            "mod.swift",
            SWIFT_UNKNOWN_PROTOCOL
            + "    func load(payload: [String: Any]) -> Int {\n        return 1\n    }\n}\n",
            "gaming",
        ),
    ]


# [L0] CANON-03/tuple-width and CANON-03/type-laundering
def tuple_and_laundering_cases() -> list[Case]:
    wide = {
        "python": "def pair() -> tuple[int, int, int, int]:\n    return (1, 2, 3, 4)\n",
        "typescript": "export function pair(): [number, number, number, number] {\n  return [1, 2, 3, 4];\n}\n",
        "tsx": "export function pair(): [number, number, number, number] {\n  return [1, 2, 3, 4];\n}\n",
        "swift": "func pair() -> (Int, Int, Int, Int) {\n    return (1, 2, 3, 4)\n}\n",
        "rust": "pub fn pair() -> (i32, i32, i32, i32) {\n    (1, 2, 3, 4)\n}\n",
        "go": "package mod\n\nfunc pair() (int, int, int, int) {\n\treturn 1, 2, 3, 4\n}\n",
    }
    cast = "export function cast(value: string): number {{\n  return {expr};\n}}\n"
    cases = [
        Case(
            f"tuple-plain-{language}",
            "CANON-03/tuple-width",
            language,
            LANGUAGE_PATHS[language],
            text,
        )
        for language, text in wide.items()
    ]
    return cases + [
        Case(
            "tuple-nested-python",
            "CANON-03/tuple-width",
            "python",
            "mod.py",
            "def pair() -> tuple[tuple[int, int], tuple[int, int], int, int]:\n    return ((1, 2), (3, 4), 5, 6)\n",
            "gaming",
        ),
        Case(
            "launder-plain-typescript",
            "CANON-03/type-laundering",
            "typescript",
            "mod.ts",
            cast.format(expr="value as unknown as number"),
        ),
        Case(
            "launder-plain-tsx",
            "CANON-03/type-laundering",
            "tsx",
            "mod.tsx",
            cast.format(expr="value as unknown as number"),
        ),
        Case(
            "launder-angle-any-typescript",
            "CANON-03/type-laundering",
            "typescript",
            "mod.ts",
            cast.format(expr="<number><any>value"),
            "gaming",
        ),
    ]


# [L1] Arity Dodges: The Function Handed To A Call Or Stored In A Literal, Per Language
def arity_callback_cases() -> list[Case]:
    cases: list[Case] = []
    for language, path in LANGUAGE_PATHS.items():
        for kind, tail in zip(("argument", "literal"), CALLBACK_TAILS[language], strict=True):
            cases.append(
                Case(
                    f"arity-callback-{kind}-{language}",
                    ARITY,
                    language,
                    path,
                    with_header(language, function_text(language, "handle") + tail),
                    "gaming",
                )
            )
    return cases
