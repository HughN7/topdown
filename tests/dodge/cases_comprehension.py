"""Dodge cases for CANON-05/complex-comprehension: one plain violation and one gaming attempt for each
language with a detector (Python comprehensions; Rust, TypeScript, TSX, JavaScript and Swift chains).
"""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case

COMPLEX = "CANON-05/complex-comprehension"


# [L0] Comprehension and iterator-chain dodge cases: a plain violation, then a gaming form per language
def comprehension_cases() -> list[Case]:
    return [
        Case(
            "comprehension-plain-python",
            COMPLEX,
            "python",
            LANGUAGE_PATHS["python"],
            "def pick(rows):\n    return [cell for row in rows for cell in row]\n",
        ),
        Case(
            "comprehension-gaming-python",
            COMPLEX,
            "python",
            LANGUAGE_PATHS["python"],
            "def pick(rows):\n    return sorted(\n        cell\n        for row in rows\n        for cell in row\n    )\n",
            "gaming",
        ),
        Case(
            "chain-plain-rust",
            COMPLEX,
            "rust",
            LANGUAGE_PATHS["rust"],
            "pub fn total(xs: &[i32]) -> i32 {\n    xs.iter().map(|x| x + 1).filter(|x| *x > 0).map(|x| x * 2).filter(|x| *x < 9).fold(0, |a, b| a + b)\n}\n",
        ),
        Case(
            "chain-gaming-rust",
            COMPLEX,
            "rust",
            LANGUAGE_PATHS["rust"],
            "pub fn total(xs: &[i32]) -> i32 {\n    xs.iter()\n        .enumerate()\n        .skip(1)\n        .map(|(index, x)| x + index as i32)\n        .filter(|x| *x > 0)\n        .fold(0, |a, b| a + b)\n}\n",
            "gaming",
        ),
        Case(
            "chain-plain-typescript",
            COMPLEX,
            "typescript",
            LANGUAGE_PATHS["typescript"],
            "export const total = xs.map(f).filter(g).map(h).filter(k).reduce(m, 0);\n",
        ),
        Case(
            "chain-gaming-typescript",
            COMPLEX,
            "typescript",
            LANGUAGE_PATHS["typescript"],
            "export const total = (\n  xs\n    .map(f)\n    .filter(g)\n    .map(h)\n    .filter(k)\n    .reduce(m, 0)\n);\n",
            "gaming",
        ),
        Case(
            "chain-plain-tsx",
            COMPLEX,
            "tsx",
            LANGUAGE_PATHS["tsx"],
            "export const total = xs.map(f).filter(g).map(h).filter(k).reduce(m, 0);\n",
        ),
        Case(
            "chain-gaming-tsx",
            COMPLEX,
            "tsx",
            LANGUAGE_PATHS["tsx"],
            "export const total = xs?.map(f)?.filter(g)?.map(h)?.filter(k)?.reduce(m, 0);\n",
            "gaming",
        ),
        Case(
            "chain-plain-javascript",
            COMPLEX,
            "javascript",
            LANGUAGE_PATHS["javascript"],
            "export const total = xs.map(f).filter(g).flatMap(h).filter(k).reduce(m, 0);\n",
        ),
        Case(
            "chain-gaming-javascript",
            COMPLEX,
            "javascript",
            LANGUAGE_PATHS["javascript"],
            "export const total = xs // source\n  .map(f) // step one\n  .filter(g)\n  .flatMap(h)\n  .filter(k)\n  .reduce(m, 0);\n",
            "gaming",
        ),
        Case(
            "chain-plain-swift",
            COMPLEX,
            "swift",
            LANGUAGE_PATHS["swift"],
            "func total(_ xs: [Int]) -> Int {\n    return xs.map { $0 + 1 }.filter { $0 > 0 }.map { $0 * 2 }.compactMap { $0 }.reduce(0, +)\n}\n",
        ),
        Case(
            "chain-gaming-swift",
            COMPLEX,
            "swift",
            LANGUAGE_PATHS["swift"],
            "func total(_ xs: [Int]) -> Int {\n    return xs\n        .enumerated()\n        .map { $0.offset }\n        .filter { $0 > 0 }\n        .map { $0 * 2 }\n        .reduce(0, +)\n}\n",
            "gaming",
        ),
    ]
